import hmac
import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from .accounts import Sessions, check_password, hash_password
from .assignments import ASSIGNMENT_QUERY, TRANSITIONS, record, seed_demo, today
from .db import Database
from .notifications import inbox, notify


STATIC = Path(__file__).with_name("static")
COOKIE = "controlpoint_session"
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=128)]
Role = Literal["manager", "employee", "admin"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
    password: Password


class UserInput(Input):
    email: EmailStr
    name: Name
    role: Role
    password: Password


class UserEdit(Input):
    name: Name
    role: Role


class AssignmentInput(Input):
    title: Title
    description: Description
    assignee_id: Annotated[int, Field(gt=0, strict=True)]
    due_date: date
    priority: Literal["low", "normal", "high"] = "normal"


class ActionInput(Input):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""


class ReadNotifications(Input):
    through_id: Annotated[int, Field(gt=0, strict=True)]


class DemoFailure(Exception):
    pass


def require_role(user, role):
    if user["role"] != role:
        raise HTTPException(403, "У вашей роли нет разрешения на это действие.")


def create_app(db=None, demo=None, demo_password=None):
    db = db or Database()
    demo = os.getenv("CONTROLPOINT_DEMO", "1" if not db.postgres else "0") == "1" if demo is None else demo
    sessions = Sessions()
    dummy_password_hash = hash_password("invalid-password")

    @asynccontextmanager
    async def lifespan(app):
        password = demo_password or os.getenv("CONTROLPOINT_DEMO_PASSWORD")
        if demo and (not password or len(password) < 8):
            raise RuntimeError("Выполните python -m controlpoint.setup_demo для создания локального пароля.")
        db.migrate()
        if demo:
            seed_demo(db, password)
        yield

    app = FastAPI(title="ControlPoint", version="1.0", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        labels = {
            "title": "Название", "description": "Описание", "due_date": "Срок",
            "assignee_id": "Исполнитель", "priority": "Приоритет", "email": "Email",
            "password": "Пароль", "name": "Имя", "role": "Роль", "note": "Комментарий",
        }
        fields = [labels.get(error["loc"][-1], str(error["loc"][-1])) for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": "Проверьте поля: " + ", ".join(dict.fromkeys(fields)) + "."})

    @app.exception_handler(DemoFailure)
    async def demo_failure(request, exc):
        return JSONResponse(status_code=500, content={"detail": "Демонстрационный сбой. Изменение статуса и запись истории отменены."})

    def current_user(request: Request):
        session = sessions.read(request.cookies.get(COOKIE))
        if session:
            user_id, version = session
            with db.transaction() as connection:
                row = db.execute(connection, "SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if row and hmac.compare_digest(version, sessions.sign(row["password_hash"])):
                return {key: row[key] for key in ("id", "email", "name", "role")}
        raise HTTPException(401, "Войдите в систему.")

    User = Annotated[dict, Depends(current_user)]

    def assignment(connection, assignment_id, user, lock=False):
        if user["role"] == "admin":
            raise HTTPException(403, "У администратора доступ к разделу пользователей.")
        if lock:
            clause = " FOR UPDATE" if db.postgres else ""
            row = db.execute(connection, "SELECT * FROM assignments WHERE id = ?" + clause, (assignment_id,)).fetchone()
        else:
            row = db.execute(connection, ASSIGNMENT_QUERY + " WHERE a.id = ?", (assignment_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Поручение не найдено.")
        if user["role"] == "employee" and row["assignee_id"] != user["id"]:
            raise HTTPException(403, "Это поручение назначено другому сотруднику.")
        return dict(row)

    def validate_assignee(connection, user_id):
        clause = " FOR UPDATE" if db.postgres else ""
        row = db.execute(connection, "SELECT role FROM users WHERE id = ?" + clause, (user_id,)).fetchone()
        if not row or row["role"] != "employee":
            raise HTTPException(422, "Выберите существующего исполнителя.")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/config")
    def config():
        return {"demo": demo}

    @app.post("/api/login")
    def login(payload: Credentials, response: Response):
        with db.transaction() as connection:
            row = db.execute(connection, "SELECT * FROM users WHERE email = ?", (payload.email.lower(),)).fetchone()
        password_hash = row["password_hash"] if row else dummy_password_hash
        if not check_password(payload.password, password_hash) or not row:
            raise HTTPException(401, "Неверный email или пароль.")
        response.set_cookie(COOKIE, sessions.issue(row["id"], password_hash), max_age=28800,
                            httponly=True, samesite="strict", secure=os.getenv("CONTROLPOINT_HTTPS") == "1")
        return {key: row[key] for key in ("id", "email", "name", "role")}

    @app.post("/api/logout")
    def logout(response: Response, user: User):
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/me")
    def me(user: User):
        return user

    @app.get("/api/users")
    def users(user: User):
        if user["role"] not in {"manager", "admin"}:
            raise HTTPException(403, "Список пользователей недоступен.")
        query = "SELECT id, name, role, email FROM users"
        if user["role"] == "manager":
            query += " WHERE role = 'employee'"
        with db.transaction() as connection:
            return [dict(row) for row in connection.execute(query + " ORDER BY name")]

    @app.post("/api/users", status_code=201)
    def create_user(payload: UserInput, user: User):
        require_role(user, "admin")
        with db.transaction(write=True) as connection:
            row = db.execute(connection, """
                INSERT INTO users (email, name, role, password_hash) VALUES (?, ?, ?, ?)
                ON CONFLICT (email) DO NOTHING RETURNING id
            """, (payload.email.lower(), payload.name, payload.role, hash_password(payload.password))).fetchone()
            if not row:
                raise HTTPException(409, "Аккаунт с таким email уже существует.")
            return dict(row)

    @app.put("/api/users/{user_id}")
    def update_user(user_id: int, payload: UserEdit, user: User):
        require_role(user, "admin")
        if user_id == user["id"] and payload.role != "admin":
            raise HTTPException(409, "Нельзя изменить роль своей учётной записи администратора.")
        with db.transaction(write=True) as connection:
            clause = " FOR UPDATE" if db.postgres else ""
            existing = db.execute(connection, "SELECT role FROM users WHERE id = ?" + clause, (user_id,)).fetchone()
            if not existing:
                raise HTTPException(404, "Пользователь не найден.")
            if existing["role"] == "employee" and payload.role != "employee":
                active = db.execute(connection, """
                    SELECT id FROM assignments WHERE assignee_id = ? AND status NOT IN ('done', 'archived') LIMIT 1
                """, (user_id,)).fetchone()
                if active:
                    raise HTTPException(409, "У сотрудника есть активные поручения. Сначала переназначьте или завершите их.")
            db.execute(connection, "UPDATE users SET name = ?, role = ? WHERE id = ?", (payload.name, payload.role, user_id))
        return {"id": user_id}

    @app.get("/api/assignments")
    def list_assignments(user: User):
        if user["role"] == "admin":
            raise HTTPException(403, "Список поручений недоступен.")
        query = ASSIGNMENT_QUERY
        params = ()
        if user["role"] == "employee":
            query += " WHERE a.assignee_id = ?"
            params = (user["id"],)
        with db.transaction() as connection:
            rows = db.execute(connection, query + " ORDER BY a.due_date, a.id", params)
            return {"today": today(), "items": [dict(row) for row in rows]}

    @app.get("/api/notifications")
    def list_notifications(user: User):
        if user["role"] == "admin":
            raise HTTPException(403, "Уведомления о поручениях недоступны.")
        with db.transaction() as connection:
            return inbox(db, connection, user)

    @app.put("/api/assignments/{assignment_id}/notifications/read")
    def read_notifications(assignment_id: int, payload: ReadNotifications, user: User):
        with db.transaction(write=True) as connection:
            assignment(connection, assignment_id, user, lock=True)
            db.execute(connection, """
                UPDATE assignment_notifications SET read_at = CURRENT_TIMESTAMP
                WHERE recipient_id = ? AND assignment_id = ? AND id <= ? AND read_at IS NULL
            """, (user["id"], assignment_id, payload.through_id))
        return {"ok": True}

    @app.get("/api/assignments/{assignment_id}")
    def detail(assignment_id: int, user: User):
        with db.transaction() as connection:
            item = assignment(connection, assignment_id, user)
            for key, table, user_column in (("history", "assignment_history", "actor_id"), ("results", "assignment_results", "author_id")):
                rows = db.execute(connection, f"""
                    SELECT entries.*, u.name AS author_name FROM {table} entries
                    JOIN users u ON u.id = entries.{user_column}
                    WHERE entries.assignment_id = ? ORDER BY entries.id DESC
                """, (assignment_id,))
                item[key] = [dict(row) for row in rows]
            return item

    @app.post("/api/assignments", status_code=201)
    def create_assignment(payload: AssignmentInput, user: User):
        require_role(user, "manager")
        with db.transaction(write=True) as connection:
            validate_assignee(connection, payload.assignee_id)
            row = db.execute(connection, """
                INSERT INTO assignments (title, description, assignee_id, due_date, priority, creator_id)
                VALUES (?, ?, ?, ?, ?, ?) RETURNING id
            """, (payload.title, payload.description, payload.assignee_id, payload.due_date.isoformat(), payload.priority, user["id"])).fetchone()
            record(db, connection, row["id"], user["id"], "create", None, "new")
            notify(db, connection, row["id"], payload.assignee_id, user["id"], "create", "employee")
            return dict(row)

    @app.put("/api/assignments/{assignment_id}")
    def edit_assignment(assignment_id: int, payload: AssignmentInput, user: User):
        require_role(user, "manager")
        with db.transaction(write=True) as connection:
            old = assignment(connection, assignment_id, user, lock=True)
            if old["status"] in {"done", "archived"}:
                raise HTTPException(409, "Выполненные и архивные поручения доступны для просмотра.")
            if old["status"] == "review" and old["assignee_id"] != payload.assignee_id:
                raise HTTPException(409, "Верните результат на доработку перед сменой исполнителя.")
            validate_assignee(connection, payload.assignee_id)
            db.execute(connection, """
                UPDATE assignments SET title = ?, description = ?, assignee_id = ?, due_date = ?, priority = ? WHERE id = ?
            """, (payload.title, payload.description, payload.assignee_id, payload.due_date.isoformat(), payload.priority, assignment_id))
            record(db, connection, assignment_id, user["id"], "edit", old["status"], old["status"])
            if old["assignee_id"] != payload.assignee_id:
                # The previous assignee no longer has access to this assignment.
                db.execute(connection, """
                    DELETE FROM assignment_notifications WHERE assignment_id = ? AND recipient_id = ?
                """, (assignment_id, old["assignee_id"]))
                notify(db, connection, assignment_id, payload.assignee_id, user["id"], "reassign", "employee")
            elif any(str(old[key]) != str(value) for key, value in payload.model_dump().items()):
                notify(db, connection, assignment_id, payload.assignee_id, user["id"], "edit", "employee")
        return {"id": assignment_id}

    @app.post("/api/assignments/{assignment_id}/actions/{action}")
    def transition(assignment_id: int, action: str, payload: ActionInput, request: Request, user: User):
        if action not in TRANSITIONS:
            raise HTTPException(404, "Действие не найдено.")
        role, allowed, new_status = TRANSITIONS[action]
        require_role(user, role)
        with db.transaction(write=True) as connection:
            item = assignment(connection, assignment_id, user, lock=True)
            old = item["status"]
            if old not in allowed:
                raise HTTPException(409, "Статус изменился. Обновите карточку поручения.")
            if action in {"submit", "return"} and not payload.note:
                raise HTTPException(422, "Введите результат или замечание.")
            if action == "submit":
                db.execute(connection, "INSERT INTO assignment_results (assignment_id, author_id, body) VALUES (?, ?, ?)",
                           (assignment_id, user["id"], payload.note))
            db.execute(connection, "UPDATE assignments SET status = ? WHERE id = ?", (new_status, assignment_id))
            if action == "approve" and demo and request.headers.get("X-ControlPoint-Demo-Failure") == "1":
                raise DemoFailure()
            record(db, connection, assignment_id, user["id"], action, old, new_status, "" if action == "submit" else payload.note)
            recipient_id, recipient_role = (item["creator_id"], "manager") if role == "employee" else (item["assignee_id"], "employee")
            notify(db, connection, assignment_id, recipient_id, user["id"], action, recipient_role)
        return {"id": assignment_id, "status": new_status}

    return app


app = create_app()

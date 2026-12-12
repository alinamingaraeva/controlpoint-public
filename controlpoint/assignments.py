from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .accounts import DEMO_ACCOUNTS, check_password, hash_password


ASSIGNMENT_QUERY = """
    SELECT a.*, assignee.name AS assignee_name, creator.name AS creator_name
    FROM assignments a
    JOIN users assignee ON assignee.id = a.assignee_id
    JOIN users creator ON creator.id = a.creator_id
"""

TRANSITIONS = {
    "start": ("employee", {"new"}, "in_progress"),
    "submit": ("employee", {"in_progress", "revision"}, "review"),
    "return": ("manager", {"review"}, "revision"),
    "approve": ("manager", {"review"}, "done"),
    "archive": ("manager", {"new", "in_progress", "review", "revision", "done"}, "archived"),
}


def today():
    return datetime.now(ZoneInfo("Europe/Moscow")).date()


def record(db, connection, assignment_id, actor_id, action, previous, current, note=""):
    db.execute(connection, """
        INSERT INTO assignment_history (assignment_id, actor_id, action, from_status, to_status, note)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (assignment_id, actor_id, action, previous, current, note))


def seed_demo(db, password):
    with db.transaction(write=True) as connection:
        if db.postgres:
            connection.execute("SELECT pg_advisory_xact_lock(143067771)")
        if connection.execute("SELECT id FROM users LIMIT 1").fetchone():
            for email, _, _ in DEMO_ACCOUNTS:
                row = db.execute(connection, "SELECT id, password_hash FROM users WHERE email = ?", (email,)).fetchone()
                if row and not check_password(password, row["password_hash"]):
                    db.execute(connection, "UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), row["id"]))
            return
        users = []
        for email, name, role in DEMO_ACCOUNTS:
            user = db.execute(connection, """
                INSERT INTO users (email, name, role, password_hash) VALUES (?, ?, ?, ?) RETURNING id
            """, (email, name, role, hash_password(password))).fetchone()
            users.append(user["id"])
        director, ivanova, petrov, _ = users
        samples = (
            ("Подготовить план открытия выставки", "Согласовать программу открытия с отделом экскурсий и собрать контакты ответственных.", ivanova, 3, "high", "new"),
            ("Проверить готовность выставочного зала", "Проверить освещение, навигацию и наличие расходных материалов в зале № 2.", petrov, -1, "high", "in_progress"),
            ("Согласовать расписание экскурсий", "Обновить расписание на следующую неделю с учётом заявок школьных групп.", ivanova, 6, "normal", "in_progress"),
            ("Предоставить отчёт по закупкам", "Собрать реестр закупок для реставрационной мастерской и указать даты поставок.", ivanova, 1, "normal", "review"),
            ("Обновить перечень оборудования", "Проверить инвентарные номера проекторов и аудиогидов.", petrov, -2, "low", "done"),
            ("Подготовить сводку посещаемости", "Сравнить посещаемость музея по неделям и отметить пиковые дни.", petrov, 8, "normal", "new"),
        )
        current_date = today()
        for title, description, assignee, offset, priority, status in samples:
            row = db.execute(connection, """
                INSERT INTO assignments (title, description, assignee_id, creator_id, due_date, priority, status)
                VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id
            """, (title, description, assignee, director, (current_date + timedelta(days=offset)).isoformat(), priority, status)).fetchone()
            assignment_id = row["id"]
            record(db, connection, assignment_id, director, "create", None, "new")
            if status != "new":
                record(db, connection, assignment_id, assignee, "start", "new", "in_progress")
            if status in {"review", "done"}:
                body = "Реестр обновлён. Все позиции сверены, даты поставок подтверждены." if status == "review" else "Инвентарные номера сверены. Перечень оборудования обновлён."
                db.execute(connection, "INSERT INTO assignment_results (assignment_id, author_id, body) VALUES (?, ?, ?)", (assignment_id, assignee, body))
                record(db, connection, assignment_id, assignee, "submit", "in_progress", "review")
            if status == "done":
                record(db, connection, assignment_id, director, "approve", "review", "done")

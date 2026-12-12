import json
import os
import secrets
import sqlite3
import subprocess
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from fastapi.testclient import TestClient

from controlpoint.accounts import hash_password
from controlpoint.app import create_app
from controlpoint.assignments import ASSIGNMENT_QUERY, today
from controlpoint.db import Database


POSTGRES = bool(os.getenv("PGHOST") or os.getenv("DATABASE_URL"))
MANAGER = "director@demo.local"
EMPLOYEE = "ivanova@demo.local"
ADMIN = "admin@demo.local"


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.password = secrets.token_urlsafe(24)
        self.temp = Path("data").resolve() / f"test-{uuid.uuid4().hex}"
        self.temp.mkdir(parents=True)
        self.addCleanup(self.clean_files)
        self.db = self.make_database()

    def clean_files(self):
        for file in self.temp.iterdir():
            file.unlink()
        self.temp.rmdir()

    def make_database(self):
        name = f"cp_test_{uuid.uuid4().hex}"
        if not POSTGRES:
            return Database(path=self.temp / f"{name}.db")
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo

        base = os.getenv("DATABASE_URL", "")
        with psycopg.connect(base, autocommit=True) as connection:
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))

        def drop_database():
            with psycopg.connect(base, autocommit=True) as connection:
                connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))

        self.addCleanup(drop_database)
        return Database(dsn=make_conninfo(base, dbname=name))

    def server(self, db=None):
        return TestClient(create_app(db or self.db, demo=True, demo_password=self.password))

    def login(self, client, email=MANAGER, password=None):
        response = client.post("/api/login", json={"email": email, "password": password or self.password})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def payload(self, client):
        employees = client.get("/api/users").json()
        assignee = next(row["id"] for row in employees if row["email"] == EMPLOYEE)
        return dict(title="Проверить реестр", description="Сверить итоговые позиции.", assignee_id=assignee,
                    due_date=today().isoformat(), priority="high")

    def action(self, client, assignment_id, action, note="", **kwargs):
        return client.post(f"/api/assignments/{assignment_id}/actions/{action}", json={"note": note}, **kwargs)

    def review_id(self, client):
        return next(item["id"] for item in client.get("/api/assignments").json()["items"] if item["status"] == "review")

    def rows(self, query, params=(), db=None):
        db = db or self.db
        with db.transaction() as connection:
            return [dict(row) for row in db.execute(connection, query, params)]

    def snapshot(self, assignment_id):
        return self.rows("""
            SELECT a.status, COUNT(h.id) AS approvals FROM assignments a
            LEFT JOIN assignment_history h ON h.assignment_id = a.id AND h.action = 'approve'
            WHERE a.id = ? GROUP BY a.id, a.status
        """, (assignment_id,))[0]

    def evidence(self, number, **details):
        print(f"CASE {number}: {json.dumps(details, ensure_ascii=False, default=str)}", flush=True)

    def test_01_crud_and_lifecycle(self):
        with self.server() as client:
            self.login(client)
            payload = self.payload(client)
            created = client.post("/api/assignments", json=payload)
            self.assertEqual(created.status_code, 201, created.text)
            assignment_id = created.json()["id"]
            path = f"/api/assignments/{assignment_id}"
            read = client.get(path)
            self.assertEqual(read.json()["title"], payload["title"])
            self.assertEqual(self.rows("SELECT title, priority FROM assignments WHERE id = ?", (assignment_id,)),
                             [{"title": payload["title"], "priority": "high"}])
            payload["priority"] = "normal"
            updated = client.put(path, json=payload)
            self.assertEqual(updated.status_code, 200, updated.text)
            self.assertEqual(client.get(path).json()["priority"], "normal")
            self.assertEqual(self.rows("SELECT priority FROM assignments WHERE id = ?", (assignment_id,)),
                             [{"priority": "normal"}])
            self.login(client, EMPLOYEE)
            inbox = client.get("/api/notifications").json()
            self.assertEqual([item["event"] for item in inbox["items"]], ["edit", "create"])
            self.assertEqual(inbox["unread"][0]["count"], 2)
            mark_read = f"{path}/notifications/read"
            older_id = inbox["items"][-1]["id"]
            self.assertEqual(client.put(mark_read, json={"through_id": older_id}).status_code, 200)
            unread = client.get("/api/notifications").json()["unread"]
            self.assertEqual(unread[0]["count"], 1)
            self.assertEqual(unread[0]["event"], "edit")
            self.assertEqual(self.action(client, assignment_id, "start").status_code, 200)
            self.assertEqual(self.action(client, assignment_id, "submit", "Первая версия реестра.").status_code, 200)
            self.login(client)
            inbox = client.get("/api/notifications").json()
            self.assertEqual([item["event"] for item in inbox["items"]], ["submit", "start"])
            self.assertEqual(self.action(client, assignment_id, "return", "Уточните даты.").status_code, 200)
            self.login(client, EMPLOYEE)
            self.assertEqual(client.get(path).json()["history"][0]["note"], "Уточните даты.")
            self.assertEqual(client.get("/api/notifications").json()["unread"][0]["event"], "return")
            self.assertEqual(self.action(client, assignment_id, "submit", "Даты уточнены.").status_code, 200)
            self.login(client)
            approved = self.action(client, assignment_id, "approve")
            self.assertEqual(approved.json()["status"], "done")
            archived = self.action(client, assignment_id, "archive")
            self.assertEqual(archived.json()["status"], "archived")
            detail = client.get(path).json()
            actions = [item["action"] for item in reversed(detail["history"])]
            self.assertEqual(actions, ["create", "edit", "start", "submit", "return", "submit", "approve", "archive"])
            self.assertEqual(len(detail["results"]), 2)
            snapshot = self.snapshot(assignment_id)
            self.assertEqual(snapshot, {"status": "archived", "approvals": 1})
            self.evidence(1, api=[created.status_code, read.status_code, updated.status_code, approved.json(), archived.json()],
                          sql=snapshot, history=actions, results=len(detail["results"]))

    def test_02_validation_and_constraints(self):
        if POSTGRES:
            from psycopg import IntegrityError
        else:
            IntegrityError = sqlite3.IntegrityError
        with self.server() as client:
            manager_id = self.login(client)
            payload = self.payload(client)
            invalid = {"empty_title": {"title": ""}, "long_title": {"title": "А" * 161},
                       "status": {"status": "invalid"}, "assignee": {"assignee_id": 990099},
                       "priority": {"priority": "invalid"}}
            replies = {}
            for name, changes in invalid.items():
                response = client.post("/api/assignments", json=payload | changes)
                self.assertEqual(response.status_code, 422, response.text)
                replies[name] = response.json()
            boundary = client.post("/api/assignments", json=payload | {"title": "А" * 160})
            self.assertEqual(boundary.status_code, 201)
            self.assertEqual(len(client.get(f"/api/assignments/{boundary.json()['id']}").json()["title"]), 160)
            sql_errors = {}
            invalid_sql = {
                "not_null": (None, payload["assignee_id"], "new", "normal"),
                "check_title": ("", payload["assignee_id"], "new", "normal"),
                "check_status": ("Тест", payload["assignee_id"], "invalid", "normal"),
                "check_priority": ("Тест", payload["assignee_id"], "new", "invalid"),
                "foreign_key": ("Тест", 990099, "new", "normal"),
            }
            for name, (title, assignee, status, priority) in invalid_sql.items():
                with self.assertRaises(IntegrityError) as failure, self.db.transaction(write=True) as connection:
                    self.db.execute(connection, """
                        INSERT INTO assignments (title, assignee_id, status, priority, creator_id, due_date, description)
                        VALUES (?, ?, ?, ?, ?, ?, 'Тест')
                    """, (title, assignee, status, priority, manager_id, payload["due_date"]))
                sql_errors[name] = getattr(failure.exception, "sqlstate", None) or failure.exception.sqlite_errorname
            with self.assertRaises(IntegrityError) as failure, self.db.transaction(write=True) as connection:
                self.db.execute(connection, """
                    INSERT INTO users (email, name, role, password_hash)
                    SELECT email, name, role, password_hash FROM users WHERE id = ?
                """, (manager_id,))
            sql_errors["unique_email"] = getattr(failure.exception, "sqlstate", None) or failure.exception.sqlite_errorname
            self.evidence(2, api_422=replies, api_title_160=boundary.status_code, sql_constraints=sql_errors)

    def test_03_persistence_after_restart(self):
        with self.server() as client:
            self.login(client)
            created = client.post("/api/assignments", json=self.payload(client))
            self.assertEqual(created.status_code, 201)
        assignment_id = created.json()["id"]
        with self.server() as restarted:
            self.login(restarted)
            response = restarted.get(f"/api/assignments/{assignment_id}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["title"], "Проверить реестр")
            self.evidence(3, after_restart=response.status_code, id=assignment_id, title=response.json()["title"])

    def test_04_transaction_rollback(self):
        with self.server() as client:
            self.login(client)
            assignment_id = self.review_id(client)
            before = self.snapshot(assignment_id)
            failed = self.action(client, assignment_id, "approve", headers={"X-ControlPoint-Demo-Failure": "1"})
            self.assertEqual(failed.status_code, 500, failed.text)
            after = self.snapshot(assignment_id)
            self.assertEqual(before, {"status": "review", "approvals": 0})
            self.assertEqual(after, before)
            query = "SELECT event FROM assignment_notifications WHERE assignment_id = ?"
            self.assertEqual(self.rows(query, (assignment_id,)), [])
            self.assertEqual(self.action(client, assignment_id, "approve").status_code, 200)
            self.assertEqual(self.rows(query, (assignment_id,)), [{"event": "approve"}])
            self.evidence(4, api_status=failed.status_code, api_body=failed.json(), sql_before=before, sql_after=after,
                          sql_successful_retry=self.snapshot(assignment_id))

    def test_05_parallel_and_repeat_approval(self):
        with self.server() as client:
            self.login(client)
            review = self.review_id(client)
            self.assertEqual(self.action(client, review, "approve").status_code, 200)
            repeated = self.action(client, review, "approve")
            self.assertEqual(repeated.status_code, 409)
            self.assertEqual(self.snapshot(review), {"status": "done", "approvals": 1})
            created = client.post("/api/assignments", json=self.payload(client))
            self.assertEqual(created.status_code, 201)
            assignment_id = created.json()["id"]
            self.login(client, EMPLOYEE)
            self.assertEqual(self.action(client, assignment_id, "start").status_code, 200)
            self.assertEqual(self.action(client, assignment_id, "submit", "Для параллельной проверки.").status_code, 200)
            self.login(client)
            barrier = Barrier(2, timeout=10)

            def approve(_):
                with TestClient(client.app) as peer:
                    self.login(peer)
                    barrier.wait()
                    return self.action(peer, assignment_id, "approve").status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                codes = sorted(pool.map(approve, range(2)))
            self.assertEqual(codes, [200, 409])
            snapshot = self.snapshot(assignment_id)
            self.assertEqual(snapshot, {"status": "done", "approvals": 1})
            query = "SELECT COUNT(*) AS n FROM assignment_notifications WHERE assignment_id = ? AND event = 'approve'"
            self.assertEqual(self.rows(query, (assignment_id,)), [{"n": 1}])
            self.evidence(5, api_parallel=codes, api_repeat=repeated.status_code, sql=snapshot)

    def test_06_role_access(self):
        with self.server() as client:
            manager = self.login(client)
            assignment_id = self.review_id(client)
            wrong_password = client.post("/api/login", json={"email": MANAGER, "password": "Wrong123!"})
            self.assertEqual(wrong_password.status_code, 401)
            self.login(client, "petrov@demo.local")
            foreign = client.get(f"/api/assignments/{assignment_id}")
            self.assertEqual(foreign.status_code, 403)
            self.assertNotIn(assignment_id, [item["id"] for item in client.get("/api/assignments").json()["items"]])
            foreign_write = self.action(client, assignment_id, "start")
            self.assertEqual(foreign_write.status_code, 403)
            self.assertEqual(client.put(f"/api/assignments/{assignment_id}/notifications/read",
                                        json={"through_id": 1}).status_code, 403)
            self.login(client, EMPLOYEE)
            approval = self.action(client, assignment_id, "approve")
            self.assertEqual(approval.status_code, 403)
            self.assertEqual(client.get("/api/users").status_code, 403)
            self.login(client, ADMIN)
            self.assertEqual(client.get("/api/assignments").status_code, 403)
            self.assertEqual(client.get("/api/notifications").status_code, 403)
            new_password = secrets.token_urlsafe(24)
            created = client.post("/api/users", json={
                "name": "Тестовый пользователь", "role": "employee", "password": new_password, "email": "new-hire@example.com",
            })
            self.assertEqual(created.status_code, 201, created.text)
            user_id = created.json()["id"]
            updated = client.put(f"/api/users/{user_id}", json={"name": "Новый руководитель", "role": "manager"})
            self.assertEqual(updated.status_code, 200, updated.text)
            self.login(client, "new-hire@example.com", new_password)
            self.assertEqual(client.get("/api/me").json()["role"], "manager")
            hashes = self.rows("SELECT password_hash FROM users WHERE id = ?", (manager,))
            self.assertNotIn(self.password, hashes[0]["password_hash"])
            self.evidence(6, foreign_detail=foreign.status_code, foreign_write=foreign_write.status_code, employee_approval=approval.status_code,
                          wrong_password=wrong_password.status_code, admin_create=created.status_code, admin_update=updated.status_code)

    def test_07_migration_and_index(self):
        self.db.migrate(target=1)
        with self.db.transaction(write=True) as connection:
            user = self.db.execute(connection, """
                INSERT INTO users (email, name, role, password_hash) VALUES (?, 'Тест', 'employee', ?) RETURNING id
            """, (EMPLOYEE, hash_password(self.password))).fetchone()["id"]
            query = """
                INSERT INTO assignments (title, assignee_id, creator_id, due_date, description)
                VALUES ('Старое поручение', ?, ?, ?, 'До миграции') RETURNING id
            """
            assignment_id = self.db.execute(connection, query, (user, user, today().isoformat())).fetchone()["id"]
        before = self.rows("SELECT id, title, description FROM assignments WHERE id = ?", (assignment_id,))[0]
        self.db.migrate()
        self.db.migrate()
        after = self.rows("SELECT id, title, description, priority FROM assignments WHERE id = ?", (assignment_id,))[0]
        self.assertEqual(after, before | {"priority": "normal"})
        self.assertEqual(self.rows("SELECT COUNT(*) AS n FROM assignments"), [{"n": 1}])
        self.assertEqual(self.rows("SELECT version FROM schema_migrations ORDER BY version"),
                         [{"version": 1}, {"version": 2}, {"version": 3}, {"version": 4}])
        with self.server() as client:
            self.login(client, EMPLOYEE)
            response = client.get(f"/api/assignments/{assignment_id}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["priority"], "normal")
        query = ASSIGNMENT_QUERY + " WHERE a.assignee_id = ? ORDER BY a.due_date, a.id"
        with self.db.transaction() as connection:
            if POSTGRES:
                # With one seed row, force the index candidate to show its suitability.
                connection.execute("SET LOCAL enable_seqscan = off")
            prefix = "EXPLAIN (COSTS OFF) " if POSTGRES else "EXPLAIN QUERY PLAN "
            plan = [dict(row) for row in self.db.execute(connection, prefix + query, (user,))]
        self.assertIn("assignments_assignee_due_idx", str(plan))
        self.evidence(7, sql_before=before, sql_after=after, api_after_migration=response.status_code, explain=plan)

    def test_08_backup_restore(self):
        with self.server() as client:
            self.login(client)
            before = self.database_contents(self.db)
            assignment_list = client.get("/api/assignments").json()["items"]
            restored = self.make_database()
            if POSTGRES:
                backup = self.temp / "controlpoint.dump"
                subprocess.run(["pg_dump", "--dbname", self.db.dsn, "--format=custom", "--file", str(backup)], check=True)
                subprocess.run(["pg_restore", "--dbname", restored.dsn, "--exit-on-error", str(backup)], check=True)
            else:
                source, destination = self.db.connect(), restored.connect()
                try:
                    source.backup(destination)
                finally:
                    source.close()
                    destination.close()
                backup = restored.path
            created = client.post("/api/assignments", json=self.payload(client))
            self.assertEqual(created.status_code, 201)
            after = self.database_contents(restored)
            self.assertEqual(after, before)
            self.assertNotEqual(self.database_contents(self.db)["assignments"], after["assignments"])
            with self.server(restored) as restored_client:
                self.login(restored_client)
                response = restored_client.get("/api/assignments")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["items"], assignment_list)
            self.evidence(8, tool="pg_dump + pg_restore" if POSTGRES else "SQLite backup API",
                          file_bytes=backup.stat().st_size, restored_rows={table: len(rows) for table, rows in after.items()},
                          new_source_assignment=created.json()["id"], restored_matches_snapshot=True, restored_api=response.status_code)

    def database_contents(self, db):
        tables = ("users", "assignments", "assignment_results", "assignment_history")
        return {name: self.rows(f"SELECT * FROM {name} ORDER BY id", db=db) for name in tables}


if __name__ == "__main__":
    unittest.main(verbosity=2)

import os
import secrets
import subprocess
import uuid

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from controlpoint.assignments import seed_demo
from controlpoint.db import Database


def main():
    base = os.getenv("DATABASE_URL", "")
    name = f"cp_backup_{uuid.uuid4().hex}"
    with psycopg.connect(base, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            db = Database(dsn=make_conninfo(base, dbname=name))
            db.migrate()
            seed_demo(db, secrets.token_urlsafe(32))
            subprocess.run(
                ["pg_dump", "--dbname", db.dsn, "--format=custom", "--file", "/tmp/controlpoint-demo.backup"],
                check=True,
            )
        finally:
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


if __name__ == "__main__":
    main()

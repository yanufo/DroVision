"""Applies the SQL files in database/migrations, in order, once each.

001_initial_schema.sql creates every table in the empty database that the
MySQL container makes (MYSQL_DATABASE). Every later schema change is a new
numbered file in database/migrations. The API runs this on startup.

Statements are split at ";", so a migration must not contain one inside a
string or comment.
"""

import logging
from pathlib import Path

from database.connection import get_connection

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
LOCK_NAME = "drovision_migrations"


def split_statements(sql):
    lines = [line for line in sql.splitlines() if not line.strip().startswith("--")]
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


def run_migrations():
    """Apply new migrations and return their filenames."""

    conn = get_connection()
    cursor = conn.cursor()
    applied_now = []

    try:
        # Two API processes starting together must not both migrate.
        # The lock is released when the connection closes.
        cursor.execute("SELECT GET_LOCK(%s, 60)", (LOCK_NAME,))
        if cursor.fetchone()[0] != 1:
            raise RuntimeError("Another process is still migrating the database.")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename VARCHAR(250) NOT NULL PRIMARY KEY,
                applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor.execute("SELECT filename FROM schema_migrations")
        applied = {row[0] for row in cursor.fetchall()}

        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.name in applied:
                continue

            logger.info("Applying migration %s", path.name)
            for statement in split_statements(path.read_text(encoding="utf-8")):
                cursor.execute(statement)

            cursor.execute(
                "INSERT INTO schema_migrations (filename) VALUES (%s)",
                (path.name,),
            )
            conn.commit()
            applied_now.append(path.name)
    finally:
        cursor.close()
        conn.close()

    return applied_now

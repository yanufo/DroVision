import os
from contextlib import contextmanager
from pathlib import Path

import mysql.connector as mysql
from dotenv import load_dotenv

# In Docker the variables come from docker-compose (env_file). This only
# fills in missing ones when running outside Docker.
load_dotenv(Path(__file__).resolve().parent.parent / "config" / ".env")


def get_connection():
    return mysql.connect(
        host=os.getenv("DB_HOST"),
        port=int(os.getenv("DB_PORT") or 3306),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME"),
        # Makes created_at and updated_at UTC. Inspection times are unaffected.
        time_zone="+00:00",
    )


@contextmanager
def transaction():
    """Yield a dictionary cursor. Commits at the end; an exception rolls back."""
    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        yield cursor
        conn.commit()
    finally:
        # Closing without a commit rolls back.
        conn.close()

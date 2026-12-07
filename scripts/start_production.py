"""Migrate safely, seed an empty public catalog, then replace this process with WSGI."""
import json
import os
import sys
from contextlib import closing
from pathlib import Path

import psycopg2

from config import BASE_DIR, Config
from scripts.setup_database import migrate


def validate_settings():
    secret = Config.SECRET_KEY or ""
    if len(secret) < 32 or secret == "replace-with-a-long-random-string":
        raise RuntimeError("Set SECRET_KEY to a random value of at least 32 characters.")
    if not Config.DATABASE_URL:
        raise RuntimeError("Set DATABASE_URL to the hosted PostgreSQL connection string.")
    if not Config.SESSION_COOKIE_SECURE:
        raise RuntimeError("Production requires SESSION_COOKIE_SECURE=1 and HTTPS.")
    if os.getenv("RAILWAY_ENVIRONMENT_ID"):
        mounted = os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "")
        if not mounted or Path(mounted).resolve() != Config.DATA_DIR.resolve():
            raise RuntimeError("Attach a persistent volume at DATA_DIR before deploying.")


def seed_empty_catalog(conn):
    """Never overwrite staff edits or republish archived programs on restart."""
    programs = json.loads((BASE_DIR / "data" / "programs.seed.json").read_text())
    fields = ("code", "name", "degree", "duration", "ects", "grant_score", "paid_score",
              "language", "description", "directions", "skills", "career", "disciplines")
    with conn, conn.cursor() as cursor:
        cursor.execute("LOCK TABLE programs IN SHARE ROW EXCLUSIVE MODE")
        cursor.execute("SELECT COUNT(*) FROM programs")
        if cursor.fetchone()[0]:
            return 0
        cursor.executemany(
            "INSERT INTO programs (" + ", ".join(fields) + ") VALUES (" +
            ", ".join(["%s"] * len(fields)) + ")",
            [tuple(program[field] for field in fields) for program in programs],
        )
    return len(programs)


def prepare():
    validate_settings()
    Config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    Config.UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)
    Config.KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
    with closing(psycopg2.connect(Config.DATABASE_URL, connect_timeout=15)) as conn:
        migrate(conn)
        count = seed_empty_catalog(conn)
    print(f"Database ready; {count} catalog programs added.", flush=True)


def main():
    prepare()
    os.execv(sys.executable, [sys.executable, "-m", "gunicorn", "--config",
                            str(BASE_DIR / "gunicorn.conf.py"), "wsgi:application"])


if __name__ == "__main__":
    main()

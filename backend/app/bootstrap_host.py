"""Prepare a hosted database before accepting HTTP traffic."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.seed_demo import current_monday, seed

DEPLOY_LOCK = 94310628


def main() -> None:
    settings = Settings()
    password = os.environ.get("DEMO_MANAGER_PASSWORD")
    if password and not 12 <= len(password) <= 256:
        raise SystemExit("DEMO_MANAGER_PASSWORD must be 12–256 characters.")

    engine = create_engine(settings.database_url)
    try:
        with engine.connect() as connection:
            if engine.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": DEPLOY_LOCK})
            try:
                command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
                print("Database migration complete.", flush=True)
                if password and seed(sessionmaker(engine), current_monday(), password, once=True):
                    print("The Urban Kitchen demo was seeded.", flush=True)
            finally:
                if engine.dialect.name == "postgresql":
                    connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": DEPLOY_LOCK})
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

"""Prepare a hosted database before accepting HTTP traffic."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.seed_demo import current_monday, seed
from app.workforce_schemas import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH

DEPLOY_LOCK = 94310628


def main() -> None:
    settings = Settings()
    password = os.environ.get("DEMO_MANAGER_PASSWORD")
    employee_password = os.environ.get("DEMO_EMPLOYEE_PASSWORD")
    for name, value in (("DEMO_MANAGER_PASSWORD", password), ("DEMO_EMPLOYEE_PASSWORD", employee_password)):
        if value and not PASSWORD_MIN_LENGTH <= len(value) <= PASSWORD_MAX_LENGTH:
            raise SystemExit(f"{name} must be {PASSWORD_MIN_LENGTH}-{PASSWORD_MAX_LENGTH} characters.")
    if employee_password and (not password or password == employee_password):
        raise SystemExit("Set a distinct DEMO_MANAGER_PASSWORD when seeding the employee login.")

    engine = create_engine(settings.database_url)
    try:
        with engine.connect() as connection:
            if engine.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": DEPLOY_LOCK})
            try:
                command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
                print("Database migration complete.", flush=True)
                if password and seed(sessionmaker(engine), current_monday(), password, employee_password, once=True):
                    print("The Urban Kitchen demo was seeded.", flush=True)
            finally:
                if engine.dialect.name == "postgresql":
                    connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": DEPLOY_LOCK})
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

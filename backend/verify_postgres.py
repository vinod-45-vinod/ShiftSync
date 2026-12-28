"""Verify the Phase 2 workflow against a running local PostgreSQL instance."""

import asyncio
import socket
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import httpx
import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

import verify_local
from app.config import Settings
from app.main import create_app

BACKEND = Path(__file__).resolve().parent


def main() -> None:
    settings = Settings()
    url = make_url(settings.database_url)
    if url.get_backend_name() != "postgresql" or url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Set DATABASE_URL to a local PostgreSQL database before running this check.")
    if not (BACKEND.parent / "frontend" / "dist" / "index.html").is_file():
        raise SystemExit("Build the frontend with npm run build in the frontend directory.")

    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            version = connection.scalar(text("SHOW server_version"))
        print(f"PASS connected to PostgreSQL {version}")
    except OperationalError as exc:
        raise SystemExit(f"Local PostgreSQL connection failed: {exc.orig}") from None
    finally:
        engine.dispose()

    command.upgrade(Config(str(BACKEND / "alembic.ini")), "head")
    print("PASS Alembic migration")

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(create_app(settings), log_level="warning"))
        runner = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        runner.start()
        try:
            deadline = monotonic() + 10
            while not server.started and runner.is_alive() and monotonic() < deadline:
                sleep(0.05)
            if not server.started:
                raise SystemExit("The local FastAPI/FastMCP app did not start.")
            print("PASS FastAPI/FastMCP startup")
            draft = asyncio.run(verify_local.main(origin, settings))

            headers = {"Authorization": f"Bearer {settings.manager_token.get_secret_value()}"}
            with httpx.Client(base_url=origin, timeout=10, trust_env=False) as http:
                http.get("/").raise_for_status()
                print("PASS built frontend served")
                changes = draft.model_dump(mode="json", include={"name", "email", "role"})
                changes["role"] = "host"
                updated = http.put(f"/api/employees/{draft.id}", headers=headers, json=changes)
                updated.raise_for_status()
                print("PASS manager REST edit")
        finally:
            server.should_exit = True
            runner.join(timeout=10)

    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT role, status FROM employees WHERE id = :id"), {"id": draft.id}
            ).one()
        assert tuple(row) == ("host", "draft"), "A fresh PostgreSQL connection did not find the saved edit"
        print(f"PASS a fresh PostgreSQL connection found the saved draft edit for {draft.email}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

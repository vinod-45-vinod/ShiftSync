from datetime import timedelta

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update

from app.main import create_app
from app.workforce_api import BROWSER_HEADER, SESSION_COOKIE
from app.workforce_models import LoginSession, utc_now


def test_browser_session_restores_expires_and_logs_out(settings, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    command.upgrade(Config("alembic.ini"), "head")
    browser = {BROWSER_HEADER: "1"}
    with TestClient(create_app(settings), base_url="https://localhost") as client:
        assert client.get("/api/workforce/auth/session", headers=browser).status_code == 401
        registered = client.post("/api/workforce/auth/register", headers=browser, json={
            "name": "Session Owner", "restaurant_name": "Session Kitchen",
            "email": "session-owner@example.com", "password": "a-fictional-password",
        })
        assert registered.status_code == 201
        assert "access_token" not in registered.json()
        cookie_header = registered.headers["set-cookie"].lower()
        assert all(part in cookie_header for part in ("httponly", "secure", "samesite=lax", "max-age=28800"))
        assert registered.headers["cache-control"] == "no-store"
        token = client.cookies.get(SESSION_COOKIE)
        restored = client.get("/api/workforce/auth/session", headers=browser)
        assert restored.status_code == 200
        assert restored.json()["email"] == "session-owner@example.com"
        assert "access_token" not in restored.json()
        assert client.get("/api/workforce/employees", headers=browser).json() == []
        assert client.post("/api/workforce/employees", json={
            "name": "Sample Employee", "email": "staff@example.com", "role": "server",
            "hourly_wage_minor": 10000, "max_weekly_hours": 40,
        }).status_code == 401
        assert client.post("/api/workforce/auth/logout", headers=browser).status_code == 204
        assert client.cookies.get(SESSION_COOKIE) is None
        assert client.get("/api/workforce/employees", headers={"Authorization": f"Bearer {token}"}).status_code == 401

        signed_in = client.post("/api/workforce/auth/login", headers=browser, json={
            "restaurant": registered.json()["restaurant"], "email": "session-owner@example.com",
            "password": "a-fictional-password",
        })
        assert signed_in.status_code == 200
        engine = create_engine(settings.database_url)
        try:
            with engine.begin() as connection:
                connection.execute(update(LoginSession).values(expires_at=utc_now() - timedelta(seconds=1)))
        finally:
            engine.dispose()
        assert client.get("/api/workforce/auth/session", headers=browser).status_code == 401

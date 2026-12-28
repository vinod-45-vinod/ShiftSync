from base64 import b64encode
from secrets import token_bytes

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.config import Settings, normalize_database_url
from app.main import create_app


def test_render_database_url_uses_installed_driver():
    assert normalize_database_url("postgresql://demo@host/database") == "postgresql+psycopg://demo@host/database"
    assert normalize_database_url("postgres://demo@host/database") == "postgresql+psycopg://demo@host/database"
    assert normalize_database_url("sqlite:///demo.db") == "sqlite:///demo.db"


def test_render_generated_token_and_host(settings, monkeypatch):
    values = settings.model_dump()
    values["manager_token"] = b64encode(token_bytes(32)).decode("ascii")
    values["render_external_hostname"] = "shiftsync.onrender.com"
    hosted = Settings.model_validate(values)
    monkeypatch.setenv("DATABASE_URL", hosted.database_url)
    command.upgrade(Config("alembic.ini"), "head")
    app = create_app(hosted)
    with TestClient(app, base_url="https://shiftsync.onrender.com") as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/live", headers={"Host": "untrusted.example"}).status_code == 400
        token = hosted.manager_token.get_secret_value()
        assert client.get("/api/employees", headers={"Authorization": "Bearer invalid-token"}).status_code == 401
        assert client.get("/api/employees", headers={"Authorization": f"Bearer {token}"}).status_code == 200

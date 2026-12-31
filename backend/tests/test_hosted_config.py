from base64 import b64encode
from secrets import token_bytes, token_hex

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.config import Settings, normalize_database_url
from app.bootstrap_host import main as bootstrap
from app.main import create_app
from app.seed_demo import EMPLOYEE_EMAIL, MANAGER_EMAIL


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


def test_split_deployment_bootstrap_and_cors(settings, monkeypatch):
    origin = "https://shift-demo.example"
    passwords = {MANAGER_EMAIL: token_hex(24), EMPLOYEE_EMAIL: token_hex(24)}
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    monkeypatch.setenv("DEMO_MANAGER_PASSWORD", passwords[MANAGER_EMAIL])
    monkeypatch.setenv("DEMO_EMPLOYEE_PASSWORD", passwords[EMPLOYEE_EMAIL])
    bootstrap()
    bootstrap()

    hosted = settings.model_copy(update={"frontend_origins": [origin], "legacy_access_enabled": False})
    with TestClient(create_app(hosted), base_url="https://localhost") as client:
        login = "/api/workforce/auth/login"
        headers = {
            "Origin": origin, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization,x-shiftsync-browser",
        }
        permitted = client.options(login, headers=headers)
        assert permitted.status_code == 200
        assert permitted.headers["Access-Control-Allow-Origin"] == origin
        assert permitted.headers["Access-Control-Allow-Credentials"] == "true"
        denied = client.options(login, headers={**headers, "Origin": "https://other.example"})
        assert "Access-Control-Allow-Origin" not in denied.headers
        assert client.post("/mcp", headers={"Origin": origin}).status_code == 403
        assert client.get("/health/ready").status_code == 200

        for email, role in ((MANAGER_EMAIL, "manager"), (EMPLOYEE_EMAIL, "employee")):
            response = client.post(login, headers={"Origin": origin}, json={
                "restaurant": "urban-kitchen", "email": email, "password": passwords[email],
            })
            assert response.status_code == 200, response.text
            assert response.headers["Access-Control-Allow-Origin"] == origin
            assert response.json()["role"] == role

        manager_login = {"restaurant": "urban-kitchen", "email": MANAGER_EMAIL}
        previous = client.post(login, json={**manager_login, "password": passwords[MANAGER_EMAIL]}).json()
        previous_auth = {"Authorization": f"Bearer {previous['access_token']}"}
        schedules_path = "/api/workforce/schedules"
        schedules = client.get(schedules_path, headers=previous_auth).json()
        assert schedules

        monkeypatch.setenv("DEMO_MANAGER_PASSWORD", "manager")
        bootstrap()
        assert client.get(schedules_path, headers=previous_auth).status_code == 401
        assert client.post(login, json={**manager_login, "password": passwords[MANAGER_EMAIL]}).status_code == 401
        updated = client.post(login, json={**manager_login, "password": "manager"})
        assert updated.status_code == 200, updated.text
        updated_auth = {"Authorization": f"Bearer {updated.json()['access_token']}"}
        bootstrap()
        assert client.get(schedules_path, headers=updated_auth).json() == schedules
        assert client.post(login, json={
            "restaurant": "urban-kitchen", "email": EMPLOYEE_EMAIL, "password": passwords[EMPLOYEE_EMAIL],
        }).status_code == 200

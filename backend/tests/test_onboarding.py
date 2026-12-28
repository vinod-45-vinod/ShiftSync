from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.main import create_app


def test_manager_approves_existing_draft_and_controls_employee_access(settings, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    migration = Config("alembic.ini")
    command.upgrade(migration, "0001_employees")
    engine = create_engine(settings.database_url)
    try:
        with engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO employees (id, name, email, role, status) "
                "VALUES (1, 'Sam Rivera', 'sam@example.com', 'server', 'draft'), "
                "(2, 'Alex Lee', 'alex@example.com', 'host', 'draft')"
            ))
        command.upgrade(migration, "head")
        manager = {"Authorization": f"Bearer {settings.manager_token.get_secret_value()}"}
        connector = {"Authorization": f"Bearer {settings.mcp_connector_token.get_secret_value()}"}
        with TestClient(create_app(settings), base_url="http://localhost") as client:
            assert client.get("/api/me").status_code == 401
            assert client.get("/api/me", headers=manager).status_code == 401
            assert client.post("/api/employees/1/approve", headers=connector).status_code == 401
            assert client.post("/api/employees/2/access", headers=manager).status_code == 409
            assert client.post("/api/employees/99/approve", headers=manager).status_code == 404
            response = client.post("/api/employees/1/approve", headers=manager)
            assert response.status_code == 200
            assert response.headers["Cache-Control"] == "no-store"
            issued = response.json()
            token = issued["access_token"]
            assert issued["employee"]["status"] == "active"
            assert client.post("/api/employees/1/approve", headers=manager).status_code == 409
            employee = {"Authorization": f"Bearer {token}"}
            profile = client.get("/api/me", headers=employee)
            assert profile.json() == issued["employee"]
            assert profile.headers["Cache-Control"] == "no-store"
            assert client.get("/api/employees", headers=employee).status_code == 401
            assert client.post("/api/employees/2/approve", headers=employee).status_code == 401
            assert "portal_token_digest" not in client.get("/api/employees", headers=manager).text
            with engine.connect() as connection:
                digest = connection.scalar(text("SELECT portal_token_digest FROM employees WHERE id = 1"))
                assert digest is not None and digest != token

            rotated = client.post("/api/employees/1/access", headers=manager).json()["access_token"]
            assert rotated != token
            assert client.get("/api/me", headers=employee).status_code == 401
            employee = {"Authorization": f"Bearer {rotated}"}
            assert client.get("/api/me", headers=employee).json()["id"] == 1
            assert client.delete("/api/employees/1/access", headers=manager).status_code == 204
            assert client.get("/api/me", headers=employee).status_code == 401
            assert client.get("/api/employees", headers=manager).json()[0]["status"] == "active"
    finally:
        engine.dispose()

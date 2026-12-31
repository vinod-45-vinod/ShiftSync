from datetime import timedelta

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text, update

from app.main import create_app
from app.workforce_auth import encode_password
from app.workforce_models import ConnectorCredential, EmployeeInvitation, utc_now
from test_mcp_http import initialize, mcp_headers, rpc

API = "/api/workforce"
PASSWORD = "bistro"


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def workspace(client, email):
    body = {
        "name": "Test Owner", "restaurant_name": "Independent Kitchen",
        "email": email, "password": PASSWORD,
    }
    assert client.post(f"{API}/auth/register", json={**body, "password": PASSWORD[:-1]}).status_code == 422
    response = client.post(f"{API}/auth/register", json=body)
    assert response.status_code == 201, response.text
    data = response.json()
    headers = auth(data["access_token"])
    for path in ("employees", "schedules", "requests", "staffing", "activity"):
        assert client.get(f"{API}/{path}", headers=headers).json() == []
    login = client.post(f"{API}/auth/login", json={
        "restaurant": data["restaurant"], "email": email, "password": PASSWORD,
    })
    assert login.status_code == 200
    return data["restaurant"], headers


def test_workspace_isolation_and_key_lifecycle(settings, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    migration = Config("alembic.ini")
    command.upgrade(migration, "0004_mcp_write_receipts")
    engine = create_engine(settings.database_url)
    try:
        with engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO users (restaurant_id, email, role, password_hash) "
                "SELECT id, :email, 'manager', :password FROM restaurants WHERE slug = 'urban-kitchen'"
            ), {"email": "legacy-owner@example.com", "password": encode_password(PASSWORD)})
    finally:
        engine.dispose()
    command.upgrade(migration, "head")
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        assert client.post(f"{API}/auth/login", json={
            "restaurant": "urban-kitchen", "email": "legacy-owner@example.com", "password": PASSWORD,
        }).status_code == 200
        slug_a, a = workspace(client, "owner-a@example.com")
        slug_b, b = workspace(client, "owner-b@example.com")
        assert slug_a != slug_b
        assert client.post(f"{API}/auth/login", json={
            "restaurant": slug_b, "email": "owner-a@example.com", "password": PASSWORD,
        }).status_code == 401
        token_a = client.post(f"{API}/connector", headers=a).json()["token"]
        token_b = client.post(f"{API}/connector", headers=b).json()["token"]
        mcp_a, mcp_b = mcp_headers(token_a), mcp_headers(token_b)
        initialize(client, mcp_a)
        initialize(client, mcp_b)
        def call(headers, name, arguments=None):
            return rpc(client, headers, "tools/call", {"name": name, "arguments": arguments or {}}).json()["result"]

        employee = call(mcp_a, "create_employee", {
            "name": "New Server", "email": "server-a@example.com", "role": "server",
        })["structuredContent"]
        schedule = call(mcp_a, "create_schedule_draft", {
            "draft": {"week_start": "2027-01-04", "assignments": []},
        })["structuredContent"]
        assert employee["status"] == "draft"
        assert call(mcp_a, "list_employees")["structuredContent"]["result"][0]["id"] == employee["id"]
        assert call(mcp_b, "list_employees")["structuredContent"]["result"] == []
        assert call(mcp_b, "get_schedule", {"schedule_id": schedule["id"]})["isError"]
        assert client.get(f"{API}/employees/{employee['id']}", headers=b).status_code == 404
        assert client.get(f"{API}/schedules/{schedule['id']}", headers=b).status_code == 404
        assert all(item["operation"] != "create_employee" for item in client.get(f"{API}/activity", headers=b).json())
        assert any(item["operation"] == "create_employee" for item in client.get(f"{API}/activity", headers=a).json())
        assert client.get(f"{API}/employees", headers=auth(token_a)).status_code == 401
        assert rpc(client, mcp_headers(a["Authorization"].split()[1]), "tools/list").status_code == 401
        assert rpc(client, mcp_headers("ssm_" + "a" * 64), "tools/list").status_code == 401
        renewed = mcp_headers(client.post(f"{API}/connector", headers=a).json()["token"])
        assert rpc(client, mcp_a, "tools/list").status_code == 401
        initialize(client, renewed)
        assert client.delete(f"{API}/connector", headers=a).status_code == 204
        assert rpc(client, renewed, "tools/list").status_code == 401
        engine = create_engine(settings.database_url)
        try:
            with engine.begin() as connection:
                connection.execute(update(ConnectorCredential).values(expires_at=utc_now() - timedelta(seconds=1)))
            assert rpc(client, mcp_b, "tools/list").status_code == 401
        finally:
            engine.dispose()
        assert client.post(f"{API}/auth/logout", headers=a).status_code == 204
        assert client.get(f"{API}/employees", headers=a).status_code == 401


def test_employee_invitation_lifecycle(settings, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    command.upgrade(Config("alembic.ini"), "head")
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        slug, manager = workspace(client, "invite-owner@example.com")
        _, other = workspace(client, "other-owner@example.com")
        created = client.post(f"{API}/employees", headers=manager, json={
            "name": "Invitee", "email": "invitee@example.com", "role": "server",
            "hourly_wage_minor": 18000, "max_weekly_hours": 30,
        })
        assert created.status_code == 201, created.text
        employee = created.json()
        path = f"{API}/employees/{employee['id']}"
        assert client.post(path + "/invitation", headers=manager).status_code == 409
        assert client.post(path + "/approve", headers=manager).status_code == 200
        assert client.post(path + "/invitation", headers=other).status_code == 404

        def invite():
            response = client.post(path + "/invitation", headers=manager)
            assert response.status_code == 201, response.text
            assert response.headers["Cache-Control"] == "no-store"
            return response.json()["token"]

        def claim(token, password=PASSWORD):
            return client.post(f"{API}/auth/invitation", json={"token": token, "password": password})

        replaced = invite()
        expired = invite()
        assert claim(replaced).status_code == 410
        engine = create_engine(settings.database_url)
        try:
            with engine.begin() as connection:
                connection.execute(update(EmployeeInvitation).values(expires_at=utc_now() - timedelta(seconds=1)))
        finally:
            engine.dispose()
        assert claim(expired).status_code == 410
        token = invite()
        assert claim(token, PASSWORD[:-1]).status_code == 422
        result = claim(token, "BISTRO")
        assert result.status_code == 200, result.text
        session = result.json()
        assert session["role"] == "employee"
        assert session["restaurant"] == slug
        assert session["email"] == employee["email"]
        staff = auth(session["access_token"])
        assert client.get(f"{API}/me", headers=staff).json()["id"] == employee["id"]
        assert client.post(f"{API}/connector", headers=staff).status_code == 403
        assert claim(token).status_code == 410
        assert client.post(path + "/invitation", headers=manager).status_code == 409
        assert client.post(f"{API}/auth/login", json={
            "restaurant": slug, "email": employee["email"], "password": "BISTRO",
        }).status_code == 200
        reset_path = path + "/password"
        assert client.put(reset_path, headers=manager, json={"password": "short"}).status_code == 422
        assert client.put(reset_path, headers=manager, json={"password": "456789"}).status_code == 204
        assert client.post(f"{API}/auth/login", json={
            "restaurant": slug, "email": employee["email"], "password": "456789",
        }).status_code == 200

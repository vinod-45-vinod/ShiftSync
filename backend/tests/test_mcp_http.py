from secrets import token_hex

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.main import create_app


def mcp_headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
    }


def rpc(client, headers, method, params=None, *, notification=False):
    payload = {"jsonrpc": "2.0", "method": method}
    if not notification:
        payload["id"] = 1
    if params is not None:
        payload["params"] = params
    return client.post("/mcp", headers=headers, json=payload)


def initialize(client, headers):
    response = rpc(client, headers, "initialize", {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "shiftsync-protocol-test", "version": "1.0.0"},
    })
    assert response.status_code == 200, response.text
    assert "Mcp-Session-Id" not in response.headers
    result = response.json()["result"]
    assert result["serverInfo"]["name"] == "ShiftSync"
    assert "tools" in result["capabilities"]
    headers["MCP-Protocol-Version"] = result["protocolVersion"]
    assert rpc(client, headers, "notifications/initialized", notification=True).status_code == 202


def test_streamable_http_draft_and_rest_edit(settings, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    command.upgrade(Config("alembic.ini"), "head")
    manager = {"Authorization": f"Bearer {settings.manager_token.get_secret_value()}"}
    connector = mcp_headers(settings.mcp_connector_token.get_secret_value())
    reader = mcp_headers(settings.mcp_read_token.get_secret_value())
    details = {"name": "Sam Rivera", "email": "SAM@example.com", "role": "server"}

    with TestClient(create_app(settings), base_url="http://localhost") as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200
        assert rpc(client, {**connector, "Host": "untrusted.example"}, "tools/list").status_code == 400
        assert rpc(client, {**connector, "Origin": "https://untrusted.example"}, "tools/list").status_code == 403
        assert rpc(client, {"Accept": connector["Accept"]}, "tools/list").status_code == 401
        assert rpc(client, mcp_headers(token_hex(32)), "tools/list").status_code == 401
        initialize(client, connector)
        tools = rpc(client, connector, "tools/list").json()["result"]["tools"]
        assert {"list_employees", "create_employee", "create_schedule_draft", "find_replacements"} <= {
            tool["name"] for tool in tools
        }
        assert not any(tool["name"] in {"publish_schedule", "approve_proposal"} for tool in tools)

        initialize(client, reader)
        assert not rpc(client, reader, "tools/call", {
            "name": "list_employees", "arguments": {},
        }).json()["result"].get("isError", False)
        denied = rpc(client, reader, "tools/call", {
            "name": "create_employee", "arguments": details,
        }).json()["result"]
        assert denied["isError"] is True
        assert "employees:draft" in denied["content"][0]["text"]
        planning = {"name": "get_planning_inputs", "arguments": {}}
        assert rpc(client, reader, "tools/call", planning).json()["result"]["isError"] is True
        assert not rpc(client, connector, "tools/call", planning).json()["result"].get("isError", False)
        schedule = rpc(client, connector, "tools/call", {
            "name": "create_schedule_draft", "arguments": {"draft": {"week_start": "2027-01-04"}},
        }).json()["result"]
        assert not schedule.get("isError", False), schedule
        assert schedule["structuredContent"]["status"] == "draft"
        assert client.get("/api/employees", headers=manager).json() == []

        call = {"name": "create_employee", "arguments": details}
        created = rpc(client, connector, "tools/call", call).json()["result"]
        assert not created.get("isError", False), created
        duplicate = rpc(client, connector, "tools/call", call).json()["result"]
        assert duplicate["isError"] is True
        records = client.get("/api/employees", headers=manager).json()
        assert len(records) == 1
        draft = records[0]
        assert draft == {"id": draft["id"], "status": "draft", **details, "email": "sam@example.com"}
        from sqlalchemy import create_engine, select
        from app.workforce_models import ActivityLog

        engine = create_engine(settings.database_url)
        with engine.connect() as connection:
            events = connection.execute(
                select(ActivityLog.result, ActivityLog.entity_id).where(
                    ActivityLog.operation == "create_employee", ActivityLog.source == "mcp",
                )
            ).all()
            assert ("success", draft["id"]) in events
            assert ("failure", None) in events
        engine.dispose()
        listing = rpc(client, connector, "tools/call", {
            "name": "list_employees", "arguments": {},
        }).json()["result"]
        assert not listing.get("isError", False)
        assert "sam@example.com" in str(listing)

        changes = {"name": "Sam R.", "email": draft["email"], "role": "host"}
        url = f"/api/employees/{draft['id']}"
        assert client.put(url, json=changes, headers=connector).status_code == 401
        edited = client.put(url, json=changes, headers=manager)
        assert edited.status_code == 200, edited.text
        assert edited.json() == {"id": draft["id"], "status": "draft", **changes}

    with TestClient(create_app(settings), base_url="http://localhost") as restarted:
        assert restarted.get("/api/employees", headers=manager).json() == [edited.json()]

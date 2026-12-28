"""Exercise the running local server and leave a draft for the browser check."""

import argparse
import asyncio
from functools import partial
from getpass import getpass
from secrets import token_hex
from urllib.parse import urlsplit

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

from app.config import Settings
from app.employees import EmployeeRecord

ORIGIN = "http://127.0.0.1:8000"


async def main(origin: str = ORIGIN, settings: Settings | None = None) -> EmployeeRecord:
    settings = settings or Settings()
    if urlsplit(origin).hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("The draft-creation check requires a local loopback server.")
    mcp_url = f"{origin}/mcp"

    def local_client(token: str) -> Client:
        transport = StreamableHttpTransport(
            mcp_url, auth=token, httpx_client_factory=partial(httpx.AsyncClient, trust_env=False),
        )
        return Client(transport, timeout=10)

    manager = {"Authorization": f"Bearer {settings.manager_token.get_secret_value()}"}
    connector = settings.mcp_connector_token.get_secret_value()
    draft_fields = {
        "name": "ShiftSync Test Employee",
        "email": f"shiftsync-smoke-{token_hex(6)}@example.com",
        "role": "server",
    }

    async with httpx.AsyncClient(base_url=origin, timeout=10, trust_env=False) as http:
        for path in ("/health/live", "/health/ready"):
            response = await http.get(path)
            response.raise_for_status()
            print(f"PASS {path}")

        rpc_request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        accept = {"Accept": "application/json, text/event-stream"}
        for headers in (accept, {**accept, "Authorization": f"Bearer {token_hex(32)}"}):
            response = await http.post("/mcp", json=rpc_request, headers=headers)
            assert response.status_code == 401, f"MCP auth returned {response.status_code}"
        response = await http.get("/api/employees", headers={"Authorization": f"Bearer {connector}"})
        assert response.status_code == 401, f"REST credential separation returned {response.status_code}"
        print("PASS anonymous and invalid MCP requests rejected, connector denied manager access")

        if settings.mcp_read_token is not None:
            async with local_client(settings.mcp_read_token.get_secret_value()) as reader:
                await reader.call_tool("list_employees")
                denied = await reader.call_tool("create_employee", draft_fields, raise_on_error=False)
                assert denied.is_error, "Read-only credential was allowed to create a draft"
            print("PASS read-only scope can list but cannot create")

        async with local_client(connector) as client:
            tools = {tool.name for tool in await client.list_tools()}
            assert {"create_employee", "list_employees"} <= tools, f"Unexpected tools: {sorted(tools)}"
            print("PASS MCP initialization and discovery")
            result = await client.call_tool("create_employee", draft_fields)
            draft = EmployeeRecord.model_validate(result.structured_content)
            assert draft.status == "draft" and draft.email == draft_fields["email"]
            print("PASS create_employee returned the new draft")

        # Reconnect to prove the record is independent of the first MCP session.
        async with local_client(connector) as client:
            result = await client.call_tool("list_employees")
            assert result.structured_content is not None, "List tool returned no structured records"
            records = [EmployeeRecord.model_validate(item) for item in result.structured_content["result"]]
            assert draft in records, "Draft missing in a second MCP session"

        response = await http.get("/api/employees", headers=manager)
        response.raise_for_status()
        assert draft.model_dump(mode="json") in response.json(), "Draft missing from manager REST API"
        print("PASS list_employees and manager REST retrieved the same stored draft")
        return draft


async def verify_hosted(endpoint: str, connector: str) -> None:
    url = urlsplit(endpoint)
    if url.scheme != "https" or not url.hostname or url.username or url.query or url.fragment or url.path != "/mcp":
        raise SystemExit("Pass the full public HTTPS URL ending in /mcp.")
    origin = f"{url.scheme}://{url.netloc}"
    async with httpx.AsyncClient(base_url=origin, timeout=90, trust_env=False) as http:
        (await http.get("/health/ready")).raise_for_status()
        print("PASS public readiness", flush=True)
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        reply = await http.post("/mcp", json=request, headers={"Accept": "application/json, text/event-stream"})
        assert reply.status_code == 401, f"Expected unauthenticated HTTP 401, got {reply.status_code}"
        print("PASS public unauthenticated MCP request rejected", flush=True)
    async with Client(endpoint, auth=connector, timeout=30) as client:
        tools = {tool.name for tool in await client.list_tools()}
        expected = {
            "list_employees", "get_scheduling_context", "get_schedule", "get_labor_costs", "list_requests",
            "find_eligible_replacements", "validate_schedule", "validate_swap", "create_employee",
            "set_employee_availability", "create_schedule_draft", "propose_shift_change", "propose_swap_approval",
        }
        assert expected <= tools, f"Missing MCP tools: {sorted(expected - tools)}"
        listing = await client.call_tool("list_employees")
        assert not listing.is_error, "Remote employee listing failed."
        print("PASS public MCP authentication, tool discovery and employee listing")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remote", help="Check a public HTTPS MCP endpoint without writing records.")
    args = parser.parse_args()
    if args.remote:
        candidate = urlsplit(args.remote)
        if candidate.scheme != "https" or candidate.path != "/mcp" or not candidate.hostname or candidate.username or candidate.query or candidate.fragment:
            parser.error("--remote requires the full public HTTPS URL ending in /mcp")
        asyncio.run(verify_hosted(args.remote, getpass("Hosted MCP connector token: ")))
    else:
        draft = asyncio.run(main())
        print(f"Browser check: open the directory, find {draft.email}, edit the job role, and refresh.")

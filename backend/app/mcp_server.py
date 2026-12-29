import logging

from anyio import to_thread
from fastmcp import FastMCP
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.employees import EmployeeService
from app.mcp_tools import (
    DRAFT_SCOPE, READ_SCOPE, WORKFORCE_DRAFT, WORKFORCE_READ, malformed_tool_input, register_tools,
)
from app.self_service import CONNECTOR_PREFIX
from app.workforce_auth import as_utc, token_digest
from app.workforce_models import ActivityLog, ConnectorCredential, utc_now

logger = logging.getLogger(__name__)
CONNECTOR_SCOPES = [READ_SCOPE, DRAFT_SCOPE, WORKFORCE_READ, WORKFORCE_DRAFT]


class WorkspaceTokenVerifier(StaticTokenVerifier):
    def __init__(self, tokens, service: EmployeeService):
        super().__init__(tokens=tokens, required_scopes=[READ_SCOPE])
        self.service = service

    def lookup(self, digest: str):
        with self.service.sessions() as session:
            row = session.scalar(select(ConnectorCredential).where(ConnectorCredential.token_digest == digest))
            if row is not None and as_utc(row.expires_at) > utc_now():
                return row.restaurant_id, int(as_utc(row.expires_at).timestamp())
        return None

    async def verify_token(self, token: str) -> AccessToken | None:
        legacy = await super().verify_token(token)
        if legacy is not None:
            return legacy
        if not token.startswith(CONNECTOR_PREFIX) or len(token) != len(CONNECTOR_PREFIX) + 64:
            return None
        match = await to_thread.run_sync(self.lookup, token_digest(token))
        if match is None:
            return None
        restaurant_id, expiry = match
        return AccessToken(
            token=token, client_id="workspace-connector", scopes=CONNECTOR_SCOPES,
            expires_at=expiry, claims={"restaurant_id": restaurant_id},
        )


class ToolActivity(Middleware):
    def __init__(self, service: EmployeeService):
        self.service = service

    def record(self, restaurant_id: int, actor: str, name: str, entity: str, entity_id: int | None, result: str):
        try:
            with self.service.sessions.begin() as session:
                session.add(ActivityLog(
                    restaurant_id=restaurant_id, actor=actor, source="mcp",
                    operation=name[:60], entity=entity, entity_id=entity_id, result=result,
                ))
        except SQLAlchemyError:
            logger.warning("Unable to persist MCP tool activity.")

    async def on_call_tool(self, context, call_next):
        token = get_access_token()
        if token is None:
            return await call_next(context)
        name = context.message.name
        args = context.message.arguments or {}
        entity, entity_id, status = "tool", None, "failure"
        try:
            result = await call_next(context)
            if name in {"list_employees", "create_employee", "set_employee_availability"}:
                entity = "employee"
            elif name in {"propose_assignment_changes", "propose_shift_change"}:
                entity = "proposal"
            elif name in {"list_requests", "validate_swap", "propose_swap_approval"}:
                entity = "request"
            elif "schedule" in name or name in {
                "find_replacements", "find_eligible_replacements", "preview_labor_cost", "get_labor_costs",
            }:
                entity = "schedule"
            value = result.structured_content
            record_id = value.get("id") if isinstance(value, dict) else None
            if record_id is None:
                record_id = args.get(f"{entity}_id")
            entity_id = record_id if type(record_id) is int and 0 < record_id < 2**31 else None
            status = "success"
            return result
        except ValidationError as exc:
            raise malformed_tool_input() from exc
        finally:
            restaurant_id = token.claims.get("restaurant_id", self.service.restaurant_id)
            await to_thread.run_sync(self.record, restaurant_id, token.client_id, name, entity, entity_id, status)


def employee_mcp(settings: Settings, service: EmployeeService):
    tokens = {
        settings.mcp_connector_token.get_secret_value(): {
            "client_id": "shiftsync-connector",
            "scopes": CONNECTOR_SCOPES,
        }
    }
    if settings.mcp_read_token is not None:
        tokens[settings.mcp_read_token.get_secret_value()] = {
            "client_id": "shiftsync-reader",
            "scopes": [READ_SCOPE],
        }
    auth = WorkspaceTokenVerifier(tokens, service)
    server = FastMCP("ShiftSync", auth=auth, mask_error_details=True)
    server.add_middleware(ToolActivity(service))
    register_tools(server, service)
    return server.http_app(path="/mcp", transport="http", stateless_http=True, json_response=True)

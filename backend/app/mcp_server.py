import logging

from anyio import to_thread
from fastmcp import FastMCP
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import Middleware
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.employees import EmployeeService
from app.mcp_tools import (
    DRAFT_SCOPE, READ_SCOPE, WORKFORCE_DRAFT, WORKFORCE_READ, malformed_tool_input, register_tools,
)
from app.workforce_models import ActivityLog

logger = logging.getLogger(__name__)


class ToolActivity(Middleware):
    def __init__(self, service: EmployeeService):
        self.service = service

    def record(self, actor: str, name: str, entity: str, entity_id: int | None, result: str):
        try:
            with self.service.sessions.begin() as session:
                session.add(ActivityLog(
                    restaurant_id=self.service.restaurant_id, actor=actor, source="mcp",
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
            await to_thread.run_sync(self.record, token.client_id, name, entity, entity_id, status)


def employee_mcp(settings: Settings, service: EmployeeService):
    tokens = {
        settings.mcp_connector_token.get_secret_value(): {
            "client_id": "shiftsync-connector",
            "scopes": [READ_SCOPE, DRAFT_SCOPE, WORKFORCE_READ, WORKFORCE_DRAFT],
        }
    }
    if settings.mcp_read_token is not None:
        tokens[settings.mcp_read_token.get_secret_value()] = {
            "client_id": "shiftsync-reader",
            "scopes": [READ_SCOPE],
        }
    auth = StaticTokenVerifier(tokens=tokens, required_scopes=[READ_SCOPE])
    server = FastMCP("ShiftSync", auth=auth, mask_error_details=True)
    server.add_middleware(ToolActivity(service))
    register_tools(server, service)
    return server.http_app(path="/mcp", transport="http", stateless_http=True, json_response=True)

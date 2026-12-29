"""Typed MCP contracts and adapters for the restaurant-scoped workforce service."""

from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
import json
from typing import Annotated, Callable, Literal, TypeVar

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_access_token
from mcp.types import ToolAnnotations
from pydantic import BaseModel, EmailStr, Field, ValidationError
from sqlalchemy import select

from app.employees import EmployeeRecord, EmployeeService, JobRole
from app.workforce import WorkforceService
from app.workforce_auth import Actor, DomainError, as_utc
from app.workforce_models import EmployeeRequest, McpWriteReceipt
from app.workforce_schemas import (
    AvailabilityInput, Candidate, CostPreview, Draft, DraftEdit, EmployeeProfile, EmployeeView, Issue,
    LaborReport, ProposalInput, ProposalView, RequestView, RestaurantSettings, ScheduleView,
    StaffingInput, ValidationReport,
)

READ_SCOPE = "employees:read"
DRAFT_SCOPE = "employees:draft"
WORKFORCE_READ = "workforce:read"
WORKFORCE_DRAFT = "workforce:draft"
READ_ONLY = ToolAnnotations(readOnlyHint=True)
DRAFT_ONLY = ToolAnnotations(destructiveHint=False, openWorldHint=False)
Identifier = Annotated[int, Field(gt=0, le=2**31 - 1)]
RetryKey = Annotated[str, Field(min_length=8, max_length=128, description="Reuse for an exact retry of the same write.")]
Response = TypeVar("Response", bound=BaseModel)


class OperationError(BaseModel):
    code: str
    explanation: str
    issues: list[Issue] = Field(default_factory=list)


def tool_error(failure: DomainError) -> ToolError:
    status = {403: "forbidden", 404: "not_found", 409: "conflict", 422: "validation_failed"}
    detail = failure.detail
    explanation = detail if isinstance(detail, str) else detail["message"]
    code = status.get(failure.status_code, "request_failed")
    if explanation.startswith("Schedule changed"):
        code = "stale_version"
    elif explanation.startswith("Retry key"):
        code = "idempotency_conflict"
    entries = detail.get("issues", []) if isinstance(detail, dict) else []
    return ToolError(OperationError(code=code, explanation=explanation, issues=entries).model_dump_json())


def malformed_tool_input() -> ToolError:
    return ToolError(OperationError(
        code="invalid_input", explanation="Check the tool input schema and use valid identifiers and values.",
    ).model_dump_json())


class PlanningRestaurant(RestaurantSettings):
    slug: str


class PlanningEmployee(EmployeeView):
    availability: list[AvailabilityInput]


class StaffingRequirement(StaffingInput):
    id: int


class ApprovedAbsence(BaseModel):
    id: int
    employee_id: int
    starts_at: datetime
    ends_at: datetime


class SchedulingContext(BaseModel):
    restaurant: PlanningRestaurant
    employees: list[PlanningEmployee]
    staffing: list[StaffingRequirement]
    approved_absences: list[ApprovedAbsence]


class WorkforceRequest(RequestView):
    affected_shifts: list["AffectedShift"] = Field(default_factory=list)


class AffectedShift(BaseModel):
    schedule_id: int
    shift_id: int
    employee_id: int
    required_role: JobRole
    starts_at: datetime
    ends_at: datetime


class SwapValidation(BaseModel):
    request_id: int
    valid: bool
    schedule_versions: dict[int, int]
    replacements: dict[int, int]
    reports: list[ValidationReport]


class AvailabilityDraft(BaseModel):
    employee_id: int
    status: Literal["draft", "pending"]
    availability: AvailabilityInput
    request_id: int | None = None


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def once(app: WorkforceService, name: str, key: str | None, inputs: dict,
         schema: type[Response], action: Callable[[], Response]) -> Response:
    if key is None:
        return action()
    app.restaurant(lock=True)
    identifier = (app.tenant, name, digest(key))
    fingerprint = digest(json.dumps(inputs, sort_keys=True, separators=(",", ":"), default=str))
    receipt = app.session.get(McpWriteReceipt, identifier)
    if receipt is not None:
        if receipt.input_digest != fingerprint:
            raise DomainError("Retry key was already used for different inputs.")
        return schema.model_validate(receipt.response)
    result = action()
    app.session.add(McpWriteReceipt(
        restaurant_id=identifier[0], tool=identifier[1], key_digest=identifier[2],
        input_digest=fingerprint, response=result.model_dump(mode="json"),
    ))
    return result


def register_tools(server: FastMCP, service: EmployeeService) -> None:
    @contextmanager
    def workforce(scope: str):
        token = get_access_token()
        if token is None or scope not in token.scopes:
            raise tool_error(DomainError(f"{scope} scope required.", 403))
        restaurant_id = token.claims.get("restaurant_id", service.restaurant_id)
        actor = Actor(restaurant_id, "manager", token.client_id, source="mcp")
        try:
            with service.sessions.begin() as session:
                yield WorkforceService(session, actor)
        except DomainError as exc:
            raise tool_error(exc) from exc
        except ValidationError as exc:
            raise malformed_tool_input() from exc

    @server.tool(annotations=READ_ONLY)
    def list_employees() -> list[EmployeeRecord]:
        """List employee IDs, profiles and statuses for the credential's restaurant."""
        with workforce(READ_SCOPE) as app:
            return [EmployeeRecord.model_validate(item.model_dump(include=set(EmployeeRecord.model_fields)))
                    for item in app.employees()]

    @server.tool(annotations=READ_ONLY)
    def get_scheduling_context() -> SchedulingContext:
        """Read active employees, availability, approved absences, staffing minima and labor budget."""
        with workforce(WORKFORCE_READ) as app:
            return SchedulingContext.model_validate(app.planning_inputs())

    @server.tool(annotations=READ_ONLY)
    def get_schedule(schedule_id: Identifier) -> ScheduleView:
        """Retrieve a week's stored schedule, version, status and assignment IDs."""
        with workforce(WORKFORCE_READ) as app:
            return app.schedule_view(app.schedule(schedule_id))

    @server.tool(annotations=READ_ONLY)
    def get_labor_costs(schedule_id: Identifier) -> LaborReport:
        """Calculate stored schedule costs by local day and role, in currency minor units."""
        with workforce(WORKFORCE_READ) as app:
            return app.validate(schedule_id).labor

    @server.tool(annotations=READ_ONLY)
    def list_requests(
        kind: Literal["leave", "absence", "swap", "availability"] | None = None,
        status: Literal["pending", "approved", "rejected"] | None = "pending",
        limit: Annotated[int, Field(ge=1, le=50)] = 25,
    ) -> list[WorkforceRequest]:
        """List requests and applicable published shifts. Accepted swaps have peer_consented=true."""
        with workforce(WORKFORCE_READ) as app:
            query = app.request_query()
            if kind is not None:
                query = query.where(EmployeeRequest.kind == kind)
            if status is not None:
                query = query.where(EmployeeRequest.status == status)
            return [WorkforceRequest(
                **RequestView.model_validate(item).model_dump(),
                affected_shifts=[AffectedShift(
                    schedule_id=row.schedule_id, shift_id=row.id, employee_id=row.employee_id,
                    required_role=row.required_role, starts_at=as_utc(row.starts_at), ends_at=as_utc(row.ends_at),
                ) for row in app.affected_shifts(item)],
            ) for item in app.session.scalars(query.order_by(EmployeeRequest.id.desc()).limit(limit))]

    @server.tool(annotations=READ_ONLY)
    def find_eligible_replacements(schedule_id: Identifier, assignment_id: Identifier) -> list[Candidate]:
        """Find replacements that pass role, availability, hours, coverage and budget validation."""
        with workforce(WORKFORCE_READ) as app:
            return app.candidates(schedule_id, assignment_id)

    @server.tool(annotations=READ_ONLY)
    def validate_schedule(schedule_id: Identifier | None = None, draft: Draft | None = None,
                          version: Identifier | None = None) -> ValidationReport:
        """Validate stored schedule by ID, an unsaved draft, or a versioned revision of an existing draft."""
        with workforce(WORKFORCE_READ) as app:
            if draft is not None and (schedule_id is None) == (version is None):
                return app.validate_draft(draft, schedule_id, version)
            if schedule_id is not None and draft is None and version is None:
                return app.validate(schedule_id)
            raise DomainError("Supply a schedule ID, a draft, or a draft with both schedule ID and version.", 422)

    @server.tool(annotations=READ_ONLY)
    def validate_swap(request_id: Identifier) -> SwapValidation:
        """Evaluate a colleague-accepted swap with current schedules and rules; no assignments are changed."""
        with workforce(WORKFORCE_READ) as app:
            _, versions, changes, reports = app.inspect_swap(request_id)
            return SwapValidation(request_id=request_id, valid=all(report.valid for report in reports),
                                  schedule_versions=versions, replacements=changes, reports=reports)

    @server.tool(annotations=DRAFT_ONLY)
    def create_employee(
        name: Annotated[str, Field(min_length=1, max_length=100)], email: EmailStr, role: JobRole,
        hourly_wage_minor: Annotated[int, Field(ge=0, le=1_000_000_000)] = 0,
        max_weekly_hours: Annotated[int, Field(ge=1, le=168)] = 40,
        idempotency_key: RetryKey | None = None,
    ) -> EmployeeRecord:
        """Create a draft employee for manager review. Wage is in currency minor units."""
        with workforce(DRAFT_SCOPE) as app:
            profile = EmployeeProfile(name=name, email=email, role=role,
                                      hourly_wage_minor=hourly_wage_minor, max_weekly_hours=max_weekly_hours)
            def create() -> EmployeeRecord:
                item = app.create_employee(profile)
                return EmployeeRecord.model_validate(item.model_dump(include=set(EmployeeRecord.model_fields)))
            return once(app, "create_employee", idempotency_key, profile.model_dump(mode="json"), EmployeeRecord, create)

    @server.tool(annotations=DRAFT_ONLY)
    def set_employee_availability(employee_id: Identifier, availability: AvailabilityInput,
                                  idempotency_key: RetryKey | None = None) -> AvailabilityDraft:
        """Set a draft employee's day availability. Active employees get a pending request for manager approval."""
        with workforce(WORKFORCE_DRAFT) as app:
            def save() -> AvailabilityDraft:
                result = app.stage_availability(employee_id, availability)
                if isinstance(result, RequestView):
                    return AvailabilityDraft(employee_id=employee_id, status="pending",
                                             availability=availability, request_id=result.id)
                return AvailabilityDraft(employee_id=employee_id, status="draft", availability=result)
            return once(app, "set_employee_availability", idempotency_key,
                        {"employee_id": employee_id, "availability": availability.model_dump(mode="json")},
                        AvailabilityDraft, save)

    @server.tool(annotations=DRAFT_ONLY)
    def create_schedule_draft(draft: Draft, schedule_id: Identifier | None = None,
                              version: Identifier | None = None, idempotency_key: RetryKey | None = None) -> ScheduleView:
        """Save validated assignments as a new draft or revise an existing unpublished draft using its version."""
        with workforce(WORKFORCE_DRAFT) as app:
            def save() -> ScheduleView:
                if schedule_id is None and version is None:
                    return app.create_schedule(draft, require_coverage=True)
                if schedule_id is None or version is None:
                    raise DomainError("Provide both schedule ID and version to revise an existing draft.", 422)
                app.restaurant(lock=True)
                app.require_valid(app.validate_draft(draft, schedule_id, version), coverage=True)
                return app.edit_schedule(schedule_id, DraftEdit(version=version, assignments=draft.assignments))
            return once(app, "create_schedule_draft", idempotency_key,
                        {"draft": draft.model_dump(mode="json"), "schedule_id": schedule_id, "version": version}, ScheduleView, save)

    @server.tool(annotations=DRAFT_ONLY)
    def propose_shift_change(schedule_id: Identifier, proposal: ProposalInput,
                             idempotency_key: RetryKey | None = None) -> ProposalView:
        """Queue one or more eligible shift replacements against a schedule version for manager approval."""
        with workforce(WORKFORCE_DRAFT) as app:
            return once(app, "propose_shift_change", idempotency_key,
                        {"schedule_id": schedule_id, "proposal": proposal.model_dump(mode="json")},
                        ProposalView, lambda: app.propose(schedule_id, proposal))

    @server.tool(annotations=DRAFT_ONLY)
    def propose_swap_approval(request_id: Identifier, note: Annotated[str, Field(max_length=500)] = "",
                              idempotency_key: RetryKey | None = None) -> RequestView:
        """Recommend an accepted, currently valid swap to the manager without approving or moving shifts."""
        with workforce(WORKFORCE_DRAFT) as app:
            return once(app, "propose_swap_approval", idempotency_key, {"request_id": request_id, "note": note},
                        RequestView, lambda: app.recommend_swap(request_id, note))

    @server.tool(annotations=READ_ONLY)
    def list_schedules() -> list[ScheduleView]:
        """List schedule IDs, versions and assignments in this restaurant."""
        with workforce(WORKFORCE_READ) as app:
            return app.list_schedules()

    @server.tool(annotations=READ_ONLY)
    def preview_labor_cost(schedule_id: Identifier, proposal: ProposalInput) -> CostPreview:
        """Compare current and proposed costs and coverage. This evaluates only the supplied changes."""
        with workforce(WORKFORCE_READ) as app:
            return app.preview(schedule_id, proposal)

    @server.tool(annotations=READ_ONLY)
    def get_planning_inputs() -> SchedulingContext:
        """Compatibility alias for get_scheduling_context."""
        return get_scheduling_context()

    @server.tool(annotations=READ_ONLY)
    def find_replacements(schedule_id: Identifier, assignment_id: Identifier) -> list[Candidate]:
        """Compatibility alias for find_eligible_replacements."""
        return find_eligible_replacements(schedule_id, assignment_id)

    @server.tool(annotations=DRAFT_ONLY)
    def propose_assignment_changes(schedule_id: Identifier, proposal: ProposalInput,
                                   idempotency_key: RetryKey | None = None) -> ProposalView:
        """Compatibility alias for propose_shift_change."""
        return propose_shift_change(schedule_id, proposal, idempotency_key)

    @server.tool(annotations=DRAFT_ONLY)
    def edit_schedule_draft(schedule_id: Identifier, draft: DraftEdit,
                            idempotency_key: RetryKey | None = None) -> ScheduleView:
        """Replace assignments on a versioned draft. Only a manager can publish it."""
        with workforce(WORKFORCE_DRAFT) as app:
            return once(app, "edit_schedule_draft", idempotency_key,
                        {"schedule_id": schedule_id, "draft": draft.model_dump(mode="json")},
                        ScheduleView, lambda: app.edit_schedule(schedule_id, draft))

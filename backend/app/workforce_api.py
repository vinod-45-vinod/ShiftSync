from math import ceil
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete
from sqlalchemy.orm import sessionmaker

from app.self_service import (
    InvitationClaim, Registration, claim_invitation, connector_status,
    invite_employee, register, revoke_connector, rotate_connector,
)
from app.workforce import WorkforceService
from app.workforce_auth import (
    TOKEN_LIFETIME, DomainError, actor_for_token, as_utc, login, token_digest, user_for_token,
)
from app.workforce_models import LoginSession, utc_now
from app.workforce_schemas import (
    ActivityView, AvailabilityInput, Candidate, CostPreview, Dashboard, Decision,
    Draft, DraftEdit, EmployeeProfile, EmployeeView, LaborReport, LeaveInput, Login, Password,
    ProposalInput, ProposalView, RequestView, RestaurantSettings, Revision, ScheduleView,
    StaffingInput, SwapInput, SwapOption, ValidationReport,
)


WORKFORCE_PATH = "/api/workforce"
SESSION_COOKIE = "shiftsync_session"
BROWSER_HEADER = "X-ShiftSync-Browser"


def workforce_router(sessions: sessionmaker, mcp_url: str = "", *, cross_site: bool = False) -> APIRouter:
    router = APIRouter(prefix=WORKFORCE_PATH, tags=["Workforce"])
    bearer = HTTPBearer(auto_error=False)

    def browser_request(request: Request) -> bool:
        # Cross-origin callers need an approved CORS preflight to send this header.
        return request.headers.get(BROWSER_HEADER) == "1"

    def cookie_options(request: Request) -> dict:
        secure = request.url.scheme == "https" or bool(mcp_url)
        return {"path": WORKFORCE_PATH, "httponly": True, "secure": secure,
                "samesite": "none" if cross_site and secure else "lax"}

    def session_token(request: Request, credentials: HTTPAuthorizationCredentials | None) -> str | None:
        if credentials:
            return credentials.credentials
        return request.cookies.get(SESSION_COOKIE) if browser_request(request) else None

    def session_response(request: Request, response: Response, auth: dict, email: str) -> dict:
        response.headers["Cache-Control"] = "no-store"
        if not browser_request(request):
            return auth
        response.set_cookie(SESSION_COOKIE, auth["access_token"], max_age=int(TOKEN_LIFETIME.total_seconds()),
                            **cookie_options(request))
        return {"email": email, "role": auth["role"], "expires_at": auth["expires_at"],
                "expires_in": ceil((as_utc(auth["expires_at"]) - utc_now()).total_seconds()),
                **({"restaurant": auth["restaurant"]} if "restaurant" in auth else {})}

    def service(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        with sessions.begin() as session:
            token = session_token(request, credentials)
            actor = actor_for_token(session, token) if token else None
            if actor is None:
                raise DomainError("Valid session required.", 401)
            yield WorkforceService(session, actor)

    scoped = Depends(service, scope="function")

    @router.post("/auth/register", status_code=201)
    def sign_up(body: Registration, request: Request, response: Response) -> dict:
        with sessions.begin() as session:
            auth = register(session, body)
        return session_response(request, response, auth, str(body.email).lower())

    @router.post("/auth/invitation")
    def accept_invitation(body: InvitationClaim, request: Request, response: Response) -> dict:
        with sessions.begin() as session:
            auth = claim_invitation(session, body)
        return session_response(request, response, auth, auth["email"])

    @router.get("/connector")
    def connector(response: Response, app: WorkforceService = scoped) -> dict:
        response.headers["Cache-Control"] = "no-store"
        return {"url": mcp_url, **connector_status(app)}

    @router.post("/connector")
    def issue_connector(response: Response, app: WorkforceService = scoped) -> dict:
        response.headers["Cache-Control"] = "no-store"
        return rotate_connector(app)

    @router.delete("/connector", status_code=204)
    def delete_connector(app: WorkforceService = scoped) -> Response:
        revoke_connector(app)
        return Response(status_code=204)

    @router.post("/auth/login")
    def sign_in(body: Login, request: Request, response: Response) -> dict:
        with sessions.begin() as session:
            auth = login(session, body)
        return session_response(request, response, auth.model_dump(), str(body.email).lower())

    @router.get("/auth/session")
    def current_session(request: Request, response: Response) -> dict:
        token = session_token(request, None)
        with sessions() as session:
            identity = user_for_token(session, token) if token else None
            if identity is None:
                raise DomainError("Valid session required.", 401)
            user, login_session = identity
            expiry = as_utc(login_session.expires_at)
            result = {"email": user.email, "role": user.role, "expires_at": expiry,
                      "expires_in": ceil((expiry - utc_now()).total_seconds())}
        response.headers["Cache-Control"] = "no-store"
        return result

    @router.post("/auth/logout", status_code=204)
    def logout(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Response:
        token = session_token(request, credentials)
        if token:
            with sessions.begin() as session:
                session.execute(delete(LoginSession).where(LoginSession.token_digest == token_digest(token)))
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        if browser_request(request):
            response.delete_cookie(SESSION_COOKIE, **cookie_options(request))
        return response

    @router.get("/me")
    def me(response: Response, app: WorkforceService = scoped) -> EmployeeView:
        response.headers["Cache-Control"] = "no-store"
        return app.employee_view(app.employee_actor())

    @router.get("/restaurant")
    def restaurant(app: WorkforceService = scoped) -> dict:
        app.actor.manager()
        return app.restaurant_settings()

    @router.get("/context")
    def restaurant_context(app: WorkforceService = scoped) -> dict:
        restaurant = app.restaurant()
        return {
            "name": restaurant.name, "timezone_name": restaurant.timezone_name,
            "currency": restaurant.currency, "role": app.actor.role,
        }

    @router.put("/restaurant")
    def update_restaurant(body: RestaurantSettings, app: WorkforceService = scoped) -> dict:
        return app.update_restaurant(body)

    @router.get("/employees")
    def employees(app: WorkforceService = scoped) -> list[EmployeeView]:
        return app.employees()

    @router.post("/employees", status_code=201)
    def create_employee(body: EmployeeProfile, app: WorkforceService = scoped) -> EmployeeView:
        return app.create_employee(body)

    @router.get("/employees/{employee_id}")
    def employee(employee_id: int, app: WorkforceService = scoped) -> EmployeeView:
        return app.employee_view(employee_id)

    @router.put("/employees/{employee_id}")
    def update_employee(employee_id: int, body: EmployeeProfile, app: WorkforceService = scoped) -> EmployeeView:
        return app.update_employee(employee_id, body)

    @router.delete("/employees/{employee_id}", status_code=204)
    def deactivate_employee(employee_id: int, app: WorkforceService = scoped) -> Response:
        app.deactivate_employee(employee_id)
        return Response(status_code=204)

    @router.post("/employees/{employee_id}/approve")
    def approve_employee(employee_id: int, app: WorkforceService = scoped) -> EmployeeView:
        return app.activate_employee(employee_id)

    @router.put("/employees/{employee_id}/password", status_code=204)
    def employee_password(employee_id: int, body: Password, app: WorkforceService = scoped) -> Response:
        app.set_employee_password(employee_id, body.password.get_secret_value())
        return Response(status_code=204)

    @router.post("/employees/{employee_id}/invitation", status_code=201)
    def employee_invitation(employee_id: int, response: Response, app: WorkforceService = scoped) -> dict:
        response.headers["Cache-Control"] = "no-store"
        return invite_employee(app, employee_id)

    @router.get("/employees/{employee_id}/availability")
    def availability(employee_id: int, app: WorkforceService = scoped) -> list[AvailabilityInput]:
        return app.availability(employee_id)

    @router.put("/employees/{employee_id}/availability")
    def set_availability(employee_id: int, body: AvailabilityInput, app: WorkforceService = scoped) -> AvailabilityInput:
        return app.set_availability(employee_id, body)

    @router.get("/staffing")
    def staffing(app: WorkforceService = scoped) -> list[dict]:
        return app.staffing()

    @router.post("/staffing", status_code=201)
    def create_staffing(body: StaffingInput, app: WorkforceService = scoped) -> dict:
        return app.create_staffing(body)

    @router.delete("/staffing/{requirement_id}", status_code=204)
    def delete_staffing(requirement_id: int, app: WorkforceService = scoped) -> Response:
        app.delete_staffing(requirement_id)
        return Response(status_code=204)

    @router.get("/schedules")
    def schedules(app: WorkforceService = scoped) -> list[ScheduleView]:
        return app.list_schedules()

    @router.post("/schedules", status_code=201)
    def create_schedule(body: Draft, app: WorkforceService = scoped) -> ScheduleView:
        return app.create_schedule(body)

    @router.get("/schedules/{schedule_id}")
    def schedule(schedule_id: int, app: WorkforceService = scoped) -> ScheduleView:
        return app.schedule_view(app.schedule(schedule_id))

    @router.put("/schedules/{schedule_id}")
    def edit_schedule(schedule_id: int, body: DraftEdit, app: WorkforceService = scoped) -> ScheduleView:
        return app.edit_schedule(schedule_id, body)

    @router.get("/schedules/{schedule_id}/validation")
    def validate_schedule(schedule_id: int, app: WorkforceService = scoped) -> ValidationReport:
        return app.validate(schedule_id)

    @router.get("/schedules/{schedule_id}/labor")
    def labor_report(schedule_id: int, app: WorkforceService = scoped) -> LaborReport:
        return app.validate(schedule_id).labor

    @router.post("/schedules/{schedule_id}/publish")
    def publish_schedule(schedule_id: int, body: Revision, app: WorkforceService = scoped) -> ScheduleView:
        return app.publish(schedule_id, body.version)

    @router.get("/schedules/{schedule_id}/assignments/{assignment_id}/replacements")
    def replacements(schedule_id: int, assignment_id: int, app: WorkforceService = scoped) -> list[Candidate]:
        return app.candidates(schedule_id, assignment_id)

    @router.get("/schedules/{schedule_id}/assignments/{assignment_id}/swap-options")
    def swap_options(schedule_id: int, assignment_id: int, app: WorkforceService = scoped) -> list[SwapOption]:
        return app.swap_options(schedule_id, assignment_id)

    @router.post("/schedules/{schedule_id}/cost-preview")
    def preview_cost(schedule_id: int, body: ProposalInput, app: WorkforceService = scoped) -> CostPreview:
        return app.preview(schedule_id, body)

    @router.post("/schedules/{schedule_id}/proposals", status_code=201)
    def propose(schedule_id: int, body: ProposalInput, app: WorkforceService = scoped) -> ProposalView:
        return app.propose(schedule_id, body)

    @router.get("/schedules/{schedule_id}/proposals")
    def proposals(schedule_id: int, app: WorkforceService = scoped) -> list[ProposalView]:
        return app.proposals(schedule_id)

    @router.post("/proposals/{proposal_id}/decision")
    def decide_proposal(proposal_id: int, body: Decision, app: WorkforceService = scoped) -> ProposalView:
        return app.decide_proposal(proposal_id, body.approve)

    @router.get("/requests")
    def requests(app: WorkforceService = scoped) -> list[RequestView]:
        return app.requests()

    @router.post("/requests/leave", status_code=201)
    def leave(body: LeaveInput, app: WorkforceService = scoped) -> RequestView:
        return app.request_leave(body)

    @router.post("/requests/availability", status_code=201)
    def availability_change(body: AvailabilityInput, app: WorkforceService = scoped) -> RequestView:
        return app.request_availability(body)

    @router.post("/requests/swaps", status_code=201)
    def request_swap(body: SwapInput, app: WorkforceService = scoped) -> RequestView:
        return app.request_swap(body)

    @router.post("/requests/{request_id}/consent")
    def consent(request_id: int, body: Decision, app: WorkforceService = scoped) -> RequestView:
        return app.consent_swap(request_id, body.approve)

    @router.post("/requests/{request_id}/decision")
    def decide_request(request_id: int, body: Decision, app: WorkforceService = scoped) -> RequestView:
        return app.decide_request(request_id, body.approve)

    @router.get("/dashboard")
    def dashboard(app: WorkforceService = scoped) -> Dashboard:
        return app.dashboard()

    @router.get("/activity")
    def activity(limit: Annotated[int, Query(ge=1, le=200)] = 50, app: WorkforceService = scoped) -> list[ActivityView]:
        return app.activity(limit)

    return router

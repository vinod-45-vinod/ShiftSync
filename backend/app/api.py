from secrets import compare_digest

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings
from app.employees import (
    DuplicateEmail, Employee, EmployeeAccess, EmployeeDetails, EmployeeNotFound,
    EmployeeRecord, EmployeeService, EmployeeStatusConflict,
)
from app.workforce_models import McpWriteReceipt, Schedule


def api_router(settings: Settings, service: EmployeeService, engine: Engine) -> APIRouter:
    router = APIRouter()
    bearer = HTTPBearer(auto_error=False)

    def require_manager(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if (
            not settings.legacy_access_enabled
            or credentials is None
            or not credentials.credentials.isascii()
            or not compare_digest(credentials.credentials, settings.manager_token.get_secret_value())
        ):
            raise HTTPException(401, "Manager authentication required.", {"WWW-Authenticate": "Bearer"})

    def require_employee(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> EmployeeRecord:
        employee = service.authenticate_employee(credentials.credentials) if settings.legacy_access_enabled and credentials else None
        if employee is None:
            raise HTTPException(401, "Employee authentication required.", {"WWW-Authenticate": "Bearer"})
        return employee

    @router.get("/health/live")
    def live():
        return {"status": "ok"}

    @router.get("/health/ready")
    def ready():
        try:
            with engine.connect() as connection:
                connection.execute(select(Employee.portal_token_digest).limit(1))
                connection.execute(select(Schedule.id).limit(1))
                connection.execute(select(McpWriteReceipt.restaurant_id).limit(1))
        except SQLAlchemyError as exc:
            raise HTTPException(503, "Employee storage unavailable.") from exc
        return {"status": "ready"}

    @router.get("/api/employees", dependencies=[Depends(require_manager)])
    def list_employees() -> list[EmployeeRecord]:
        return service.list()

    @router.put("/api/employees/{employee_id}", dependencies=[Depends(require_manager)])
    def update_employee(employee_id: int, details: EmployeeDetails) -> EmployeeRecord:
        try:
            return service.update(employee_id, details)
        except EmployeeNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except DuplicateEmail as exc:
            raise HTTPException(409, str(exc)) from exc

    def issue_access(employee_id: int, response: Response, *, approve: bool = False) -> EmployeeAccess:
        try:
            access = service.issue_portal_access(employee_id, approve=approve)
        except EmployeeNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except EmployeeStatusConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        response.headers["Cache-Control"] = "no-store"
        return access

    @router.post("/api/employees/{employee_id}/approve", dependencies=[Depends(require_manager)])
    def approve_employee(employee_id: int, response: Response) -> EmployeeAccess:
        return issue_access(employee_id, response, approve=True)

    @router.post("/api/employees/{employee_id}/access", dependencies=[Depends(require_manager)])
    def rotate_employee_access(employee_id: int, response: Response) -> EmployeeAccess:
        return issue_access(employee_id, response)

    @router.delete("/api/employees/{employee_id}/access", status_code=204, dependencies=[Depends(require_manager)])
    def revoke_employee_access(employee_id: int) -> Response:
        try:
            service.revoke_portal_access(employee_id)
        except EmployeeNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        return Response(status_code=204)

    @router.get("/api/me")
    def employee_profile(response: Response, employee: EmployeeRecord = Depends(require_employee)) -> EmployeeRecord:
        response.headers["Cache-Control"] = "no-store"
        return employee

    return router

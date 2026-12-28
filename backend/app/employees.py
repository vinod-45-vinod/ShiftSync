from enum import StrEnum
from hashlib import sha256
from secrets import token_hex
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, StringConstraints, field_validator
from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class JobRole(StrEnum):
    CHEF = "chef"
    CASHIER = "cashier"
    CLEANER = "cleaner"
    SERVER = "server"
    COOK = "cook"
    HOST = "host"
    BARTENDER = "bartender"
    DISHWASHER = "dishwasher"


class Employee(Base):
    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("restaurant_id", "email", name="uq_employees_restaurant_email"),
        UniqueConstraint("restaurant_id", "id", name="uq_employees_restaurant_id"),
        CheckConstraint("status IN ('draft', 'active', 'inactive')", name="ck_employees_status"),
        Index("ix_employees_portal_token_digest", "portal_token_digest", unique=True),
        CheckConstraint("hourly_wage_minor >= 0", name="ck_employees_wage"),
        CheckConstraint("max_weekly_hours BETWEEN 1 AND 168", name="ck_employees_weekly_hours"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20))
    portal_token_digest: Mapped[str | None] = mapped_column(String(64))
    restaurant_id: Mapped[int] = mapped_column(ForeignKey("restaurants.id"), default=1, server_default="1")
    hourly_wage_minor: Mapped[int] = mapped_column(default=0, server_default="0")
    max_weekly_hours: Mapped[int] = mapped_column(default=40, server_default="40")


class EmployeeDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    email: EmailStr
    role: JobRole

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()


class EmployeeRecord(EmployeeDetails):
    model_config = ConfigDict(from_attributes=True)
    id: int
    status: str


class DuplicateEmail(ValueError):
    pass


class EmployeeNotFound(ValueError):
    pass


class EmployeeStatusConflict(ValueError):
    pass


class EmployeeAccess(BaseModel):
    employee: EmployeeRecord
    access_token: str


def store_draft(session, restaurant_id: int, details: EmployeeDetails, **employment) -> Employee:
    employee = Employee(
        name=details.name, email=details.email, role=details.role, status="draft",
        restaurant_id=restaurant_id, **employment,
    )
    session.add(employee)
    session.flush()
    return employee


class EmployeeService:
    def __init__(self, sessions: sessionmaker, restaurant_id: int = 1):
        self.sessions = sessions
        self.restaurant_id = restaurant_id

    def list(self) -> list[EmployeeRecord]:
        with self.sessions() as session:
            records = session.scalars(select(Employee).where(Employee.restaurant_id == self.restaurant_id).order_by(Employee.id))
            return [EmployeeRecord.model_validate(record) for record in records]

    def create_draft(self, details: EmployeeDetails, *, source: str = "rest") -> EmployeeRecord:
        from app.workforce_models import ActivityLog

        try:
            with self.sessions.begin() as session:
                self.lock_restaurant(session)
                record = store_draft(session, self.restaurant_id, details)
                session.add(ActivityLog(
                    restaurant_id=self.restaurant_id, actor="connector" if source == "mcp" else "legacy-manager",
                    source=source, operation="create_draft", entity="employee", entity_id=record.id,
                ))
                return EmployeeRecord.model_validate(record)
        except IntegrityError as exc:
            raise DuplicateEmail("This employee email already exists.") from exc

    def update(self, employee_id: int, details: EmployeeDetails) -> EmployeeRecord:
        from app.workforce_models import User

        try:
            with self.sessions.begin() as session:
                self.lock_restaurant(session)
                record = self.find(session, employee_id)
                if record is None:
                    raise EmployeeNotFound("Employee not found.")
                for field, value in details.model_dump(mode="json").items():
                    setattr(record, field, value)
                user = session.scalar(select(User).where(
                    User.restaurant_id == self.restaurant_id, User.employee_id == employee_id,
                ))
                if user:
                    user.email = details.email
                self.audit(session, "update", employee_id)
                session.flush()
                return EmployeeRecord.model_validate(record)
        except IntegrityError as exc:
            raise DuplicateEmail("This employee email already exists.") from exc

    def issue_portal_access(self, employee_id: int, *, approve: bool = False) -> EmployeeAccess:
        token = token_hex(32)
        required_status = "draft" if approve else "active"
        with self.sessions.begin() as session:
            self.lock_restaurant(session)
            employee = session.scalar(
                update(Employee)
                .where(Employee.id == employee_id, Employee.restaurant_id == self.restaurant_id, Employee.status == required_status)
                .values(status="active", portal_token_digest=sha256(token.encode("ascii")).hexdigest())
                .returning(Employee)
            )
            if employee is None:
                if self.find(session, employee_id) is None:
                    raise EmployeeNotFound("Employee not found.")
                raise EmployeeStatusConflict(f"Employee must be {required_status} to perform this action.")
            self.audit(session, "approve" if approve else "issue_portal_access", employee_id)
            return EmployeeAccess(employee=EmployeeRecord.model_validate(employee), access_token=token)

    def revoke_portal_access(self, employee_id: int) -> None:
        with self.sessions.begin() as session:
            self.lock_restaurant(session)
            employee = self.find(session, employee_id)
            if employee is None:
                raise EmployeeNotFound("Employee not found.")
            employee.portal_token_digest = None
            self.audit(session, "revoke_portal_access", employee_id)

    def authenticate_employee(self, token: str) -> EmployeeRecord | None:
        if len(token) != 64 or not token.isascii() or not token.isalnum():
            return None
        digest = sha256(token.encode("ascii")).hexdigest()
        with self.sessions() as session:
            employee = session.scalar(
                select(Employee).where(
                    Employee.restaurant_id == self.restaurant_id,
                    Employee.status == "active", Employee.portal_token_digest == digest,
                )
            )
            return EmployeeRecord.model_validate(employee) if employee is not None else None

    def find(self, session, employee_id: int) -> Employee | None:
        return session.scalar(select(Employee).where(
            Employee.id == employee_id, Employee.restaurant_id == self.restaurant_id,
        ))

    def lock_restaurant(self, session) -> None:
        from app.workforce_models import Restaurant

        session.get(Restaurant, self.restaurant_id, with_for_update=True)

    def audit(self, session, operation: str, employee_id: int) -> None:
        from app.workforce_models import ActivityLog

        session.add(ActivityLog(
            restaurant_id=self.restaurant_id, actor="legacy-manager", source="rest",
            operation=operation, entity="employee", entity_id=employee_id,
        ))

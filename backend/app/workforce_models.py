from datetime import date, datetime, time, timezone

from sqlalchemy import (
    JSON, BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint,
    Index, String, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.employees import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (CheckConstraint("weekly_budget_minor >= 0", name="ck_restaurants_budget"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    timezone_name: Mapped[str] = mapped_column(String(80))
    currency: Mapped[str] = mapped_column(String(3))
    weekly_budget_minor: Mapped[int] = mapped_column(BigInteger)
    enforce_budget: Mapped[bool] = mapped_column(default=True)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("restaurant_id", "email", name="uq_users_restaurant_email"),
        UniqueConstraint("employee_id", name="uq_users_employee"),
        ForeignKeyConstraint(["restaurant_id", "employee_id"], ["employees.restaurant_id", "employees.id"]),
        CheckConstraint("(role = 'manager' AND employee_id IS NULL) OR (role = 'employee' AND employee_id IS NOT NULL)", name="ck_users_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(ForeignKey("restaurants.id"))
    employee_id: Mapped[int | None]
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(180))
    display_name: Mapped[str | None] = mapped_column(String(100))


class ConnectorCredential(Base):
    __tablename__ = "connector_credentials"

    restaurant_id: Mapped[int] = mapped_column(ForeignKey("restaurants.id"), primary_key=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class EmployeeInvitation(Base):
    __tablename__ = "employee_invitations"
    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id", "employee_id"], ["employees.restaurant_id", "employees.id"]),
    )

    employee_id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int]
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(254))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LoginSession(Base):
    __tablename__ = "login_sessions"

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Availability(Base):
    __tablename__ = "availability"
    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id", "employee_id"], ["employees.restaurant_id", "employees.id"]),
        CheckConstraint(
            "(specific_date IS NOT NULL AND weekday IS NULL) OR (specific_date IS NULL AND weekday BETWEEN 0 AND 6 AND weekday IS NOT NULL)",
            name="ck_availability_day",
        ),
        Index("ix_availability_employee_day", "restaurant_id", "employee_id", "specific_date", "weekday"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int]
    employee_id: Mapped[int]
    specific_date: Mapped[date | None]
    weekday: Mapped[int | None]
    windows: Mapped[list] = mapped_column(JSON)


class StaffingRequirement(Base):
    __tablename__ = "staffing_requirements"
    __table_args__ = (
        CheckConstraint(
            "(specific_date IS NOT NULL AND weekday IS NULL) OR (specific_date IS NULL AND weekday BETWEEN 0 AND 6 AND weekday IS NOT NULL)",
            name="ck_staffing_day",
        ),
        CheckConstraint("minimum_count > 0 AND start_time <> end_time", name="ck_staffing_window"),
        Index("ix_staffing_restaurant_day", "restaurant_id", "specific_date", "weekday"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(ForeignKey("restaurants.id"))
    specific_date: Mapped[date | None]
    weekday: Mapped[int | None]
    start_time: Mapped[time]
    end_time: Mapped[time]
    role: Mapped[str] = mapped_column(String(30))
    minimum_count: Mapped[int]


class Schedule(Base):
    __tablename__ = "schedules"
    __table_args__ = (
        UniqueConstraint("restaurant_id", "week_start", name="uq_schedules_restaurant_week"),
        UniqueConstraint("restaurant_id", "id", name="uq_schedules_restaurant_id"),
        CheckConstraint("version >= 1 AND status IN ('draft', 'published')", name="ck_schedules_state"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(ForeignKey("restaurants.id"))
    week_start: Mapped[date]
    status: Mapped[str] = mapped_column(String(20), default="draft")
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ShiftAssignment(Base):
    __tablename__ = "shift_assignments"
    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id", "schedule_id"], ["schedules.restaurant_id", "schedules.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["restaurant_id", "employee_id"], ["employees.restaurant_id", "employees.id"]),
        CheckConstraint("starts_at < ends_at AND wage_minor >= 0", name="ck_shift_range"),
        Index("ix_shifts_schedule", "restaurant_id", "schedule_id"),
        Index("ix_shifts_employee_time", "restaurant_id", "employee_id", "starts_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int]
    schedule_id: Mapped[int]
    employee_id: Mapped[int]
    required_role: Mapped[str] = mapped_column(String(30))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    wage_minor: Mapped[int]


class EmployeeRequest(Base):
    __tablename__ = "employee_requests"
    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id", "employee_id"], ["employees.restaurant_id", "employees.id"]),
        CheckConstraint("kind IN ('leave', 'absence', 'availability', 'swap')", name="ck_requests_kind"),
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_requests_status"),
        CheckConstraint(
            "kind NOT IN ('leave', 'absence') OR (starts_at IS NOT NULL AND ends_at IS NOT NULL AND starts_at < ends_at)",
            name="ck_requests_period",
        ),
        Index("ix_requests_restaurant_employee_status", "restaurant_id", "employee_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int]
    employee_id: Mapped[int]
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProposedChange(Base):
    __tablename__ = "proposed_changes"
    __table_args__ = (
        ForeignKeyConstraint(["restaurant_id", "schedule_id"], ["schedules.restaurant_id", "schedules.id"]),
        CheckConstraint("status IN ('pending', 'approved', 'rejected') AND base_version >= 1", name="ck_proposals_state"),
        Index("ix_proposals_schedule", "restaurant_id", "schedule_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int]
    schedule_id: Mapped[int]
    base_version: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="pending")
    changes: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    __table_args__ = (Index("ix_activity_restaurant_timestamp", "restaurant_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(ForeignKey("restaurants.id"))
    actor: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(20))
    operation: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[int | None]
    result: Mapped[str] = mapped_column(String(60), default="success")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class McpWriteReceipt(Base):
    __tablename__ = "mcp_write_receipts"

    restaurant_id: Mapped[int] = mapped_column(ForeignKey("restaurants.id"), primary_key=True)
    tool: Mapped[str] = mapped_column(String(60), primary_key=True)
    key_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    input_digest: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

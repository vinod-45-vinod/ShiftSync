from datetime import date, datetime, time, timezone
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator, model_validator

from app.employees import EmployeeDetails, EmployeeRecord, JobRole

Money = Annotated[int, Field(ge=0, le=1_000_000_000)]
Version = Annotated[int, Field(ge=1)]
PASSWORD_MIN_LENGTH = 6
PASSWORD_MAX_LENGTH = 256


def stored_utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


StoredInstant = Annotated[datetime, AfterValidator(stored_utc)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    restaurant: str = Field(min_length=1, max_length=80)
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class Password(Input):
    password: SecretStr = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class AuthSession(BaseModel):
    access_token: str
    expires_at: datetime
    role: Literal["manager", "employee"]
    token_type: Literal["bearer"] = "bearer"


class RestaurantSettings(Input):
    name: str = Field(min_length=1, max_length=120)
    timezone_name: str = Field(min_length=1, max_length=80)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    weekly_budget_minor: Money
    enforce_budget: bool

    @field_validator("timezone_name")
    @classmethod
    def known_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use a supported IANA timezone.") from exc
        return value


class EmployeeProfile(EmployeeDetails):
    hourly_wage_minor: Money
    max_weekly_hours: int = Field(ge=1, le=168)


class EmployeeView(EmployeeRecord):
    hourly_wage_minor: int
    max_weekly_hours: int


class DaySelector(Input):
    weekday: int | None = Field(default=None, ge=0, le=6)
    specific_date: date | None = None

    @model_validator(mode="after")
    def exactly_one_day(self):
        if (self.weekday is None) == (self.specific_date is None):
            raise ValueError("Provide exactly one weekday or specific date.")
        return self


class Window(Input):
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def validate_local_times(self):
        if self.start_time.tzinfo or self.end_time.tzinfo or self.start_time == self.end_time:
            raise ValueError("Use distinct local times without UTC offsets.")
        return self


class AvailabilityInput(DaySelector):
    windows: list[Window] = Field(max_length=12)


class StaffingInput(DaySelector, Window):
    role: JobRole
    minimum_count: int = Field(ge=1, le=50)


class Interval(Input):
    starts_at: AwareDatetime
    ends_at: AwareDatetime

    @model_validator(mode="after")
    def check_interval(self):
        self.starts_at = self.starts_at.astimezone(timezone.utc)
        self.ends_at = self.ends_at.astimezone(timezone.utc)
        if self.ends_at <= self.starts_at:
            raise ValueError("End must follow start.")
        return self


class AssignmentInput(Interval):
    employee_id: int = Field(gt=0)
    required_role: JobRole

    @model_validator(mode="after")
    def shift_duration(self):
        if (self.ends_at - self.starts_at).total_seconds() > 86_400:
            raise ValueError("A shift may last at most 24 hours.")
        if any(value.second or value.microsecond for value in (self.starts_at, self.ends_at)):
            raise ValueError("Use whole-minute shift boundaries.")
        return self


class AssignmentView(AssignmentInput):
    model_config = ConfigDict(from_attributes=True)
    id: int
    wage_minor: int | None


class Draft(Input):
    week_start: date
    assignments: list[AssignmentInput] = Field(default_factory=list, max_length=500)

    @field_validator("week_start")
    @classmethod
    def monday(cls, value):
        if value.weekday() != 0 or not 2000 <= value.year <= 2100:
            raise ValueError("Week start must be a Monday between 2000 and 2100.")
        return value


class Revision(Input):
    version: Version


class DraftEdit(Revision):
    assignments: list[AssignmentInput] = Field(max_length=500)


class ScheduleView(BaseModel):
    id: int
    week_start: date
    status: Literal["draft", "published"]
    version: int
    created_at: datetime
    updated_at: datetime
    published_at: datetime | None
    assignments: list[AssignmentView]


class Replacement(Input):
    assignment_id: int = Field(gt=0)
    employee_id: int = Field(gt=0)


class ProposalInput(Revision):
    changes: list[Replacement] = Field(min_length=1, max_length=100)

    @field_validator("changes")
    @classmethod
    def distinct_assignments(cls, value):
        if len({change.assignment_id for change in value}) != len(value):
            raise ValueError("Each assignment may occur only once.")
        return value


class LeaveInput(Interval):
    kind: Literal["leave", "absence"]
    note: str = Field(default="", max_length=500)


class SwapInput(Input):
    own_assignment_id: int = Field(gt=0)
    colleague_assignment_id: int = Field(gt=0)
    note: str = Field(default="", max_length=500)


class SwapOption(BaseModel):
    assignment_id: int
    required_role: JobRole
    starts_at: datetime
    ends_at: datetime


class Decision(Input):
    approve: bool


class Issue(BaseModel):
    code: str
    detail: str
    employee_id: int | None = None
    shift_id: int | None = None
    assignment_index: int | None = None


class Coverage(BaseModel):
    requirement_id: int
    role: JobRole
    starts_at: datetime
    ends_at: datetime
    minimum_count: int
    covered_count: int


class LaborReport(BaseModel):
    currency: str
    cost_minor: int
    budget_minor: int
    remaining_minor: int
    budget_enforced: bool
    by_role_minor: dict[str, int] = Field(default_factory=dict)
    by_day_minor: dict[date, int] = Field(default_factory=dict)


class WeekHours(BaseModel):
    employee_id: int
    week_start: date
    minutes: int


class ValidationReport(BaseModel):
    valid: bool
    issues: list[Issue]
    coverage: list[Coverage]
    labor: LaborReport
    weekly_minutes: list[WeekHours] = Field(default_factory=list)


class RequestView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    employee_id: int
    kind: str
    status: str
    starts_at: StoredInstant | None
    ends_at: StoredInstant | None
    payload: dict
    note: str
    created_at: StoredInstant
    decided_at: StoredInstant | None


class ProposalView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    schedule_id: int
    base_version: int
    status: str
    changes: list[Replacement]
    created_at: StoredInstant
    decided_at: StoredInstant | None


class CostPreview(BaseModel):
    current_cost_minor: int
    projected_cost_minor: int
    savings_minor: int
    validation: ValidationReport


class Candidate(BaseModel):
    employee_id: int
    name: str
    hourly_wage_minor: int
    projected_cost_minor: int
    savings_minor: int
    role: JobRole
    available: bool
    resulting_weekly_minutes: list[WeekHours]


class Dashboard(BaseModel):
    active_employees: int
    pending_requests: int
    pending_proposals: int
    draft_schedules: int
    published_schedules: int


class ActivityView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    actor: str
    source: str
    operation: str
    entity: str
    entity_id: int | None
    result: str
    created_at: StoredInstant

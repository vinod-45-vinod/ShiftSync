from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.schedule_rules import Shift, available, cost, local_time, window
from app.workforce import WorkforceService
from app.workforce_auth import Actor, DomainError
from app.workforce_models import Availability
from app.workforce_schemas import AssignmentInput, AvailabilityInput, Draft, EmployeeProfile, RestaurantSettings, StaffingInput, Window

ZONE = ZoneInfo("Asia/Kolkata")
WEEK = date(2027, 1, 4)


def shift(employee_id, day, start, end, end_day=None, role="server"):
    return AssignmentInput(
        employee_id=employee_id, required_role=role,
        starts_at=datetime.combine(day, time.fromisoformat(start), ZONE),
        ends_at=datetime.combine(end_day or day, time.fromisoformat(end), ZONE),
    )


def test_decimal_rounding_and_overnight_windows():
    sunday = date(2027, 1, 10)
    monday = date(2027, 1, 11)
    assignment = shift(1, sunday, "22:00", "02:00", monday)
    times = Window(start_time=time(22), end_time=time(2))
    assert window(sunday, times, ZONE) == (assignment.starts_at, assignment.ends_at)
    record = Availability(weekday=6, windows=[times.model_dump(mode="json")])
    assert available(assignment, [record], ZONE)
    assert not available(assignment, [record, Availability(specific_date=monday, windows=[])], ZONE)
    midnight = local_time(monday, time(0), ZONE)
    assert cost([Shift(assignment, 12_345)], assignment.starts_at, midnight) == 24_690
    minute = shift(1, sunday, "22:00", "22:01")
    assert cost([Shift(minute, 123)], minute.starts_at, minute.ends_at) == 2


@pytest.mark.parametrize(("day", "clock"), [
    (date(2027, 3, 14), time(2, 30)),
    (date(2027, 11, 7), time(1, 30)),
])
def test_dst_requires_unambiguous_local_boundaries(day, clock):
    with pytest.raises(DomainError, match="ambiguous or nonexistent"):
        local_time(day, clock, ZoneInfo("America/New_York"))
    assert local_time(day, time(12), ZoneInfo("America/New_York")).tzinfo == timezone.utc


@pytest.fixture
def services(settings, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(settings.database_url)
    with sessionmaker(engine).begin() as session:
        service = WorkforceService(session, Actor(1, "manager", "test"))
        employee = service.create_employee(EmployeeProfile(
            name="Case Test", email="case@example.com", role="server", hourly_wage_minor=15_000, max_weekly_hours=6,
        ))
        for weekday in range(7):
            service.set_availability(employee.id, AvailabilityInput(
                weekday=weekday, windows=[{"start_time": "09:00", "end_time": "18:00"}],
            ))
        yield service, employee.id
    engine.dispose()


def issue_codes(exc):
    return {issue["code"] for issue in exc.value.detail["issues"]}


def test_rule_rejections_and_published_cross_week_conflict(services):
    app, employee = services
    assignment = shift(employee, WEEK, "09:00", "16:00", role="cashier")
    with pytest.raises(DomainError) as invalid:
        app.create_schedule(Draft(week_start=WEEK, assignments=[assignment]))
    assert {"inactive", "role", "hours"} <= issue_codes(invalid)
    app.activate_employee(employee)
    with pytest.raises(DomainError) as invalid:
        app.create_schedule(Draft(week_start=WEEK, assignments=[shift(employee, WEEK, "06:00", "09:00")]))
    assert "availability" in issue_codes(invalid)
    app.update_restaurant(RestaurantSettings(
        name="The Urban Kitchen", timezone_name="Asia/Kolkata", currency="INR",
        weekly_budget_minor=100, enforce_budget=True,
    ))
    with pytest.raises(DomainError) as invalid:
        app.create_schedule(Draft(week_start=WEEK, assignments=[shift(employee, WEEK, "10:00", "11:00")]))
    assert "budget" in issue_codes(invalid)
    app.update_restaurant(RestaurantSettings(
        name="The Urban Kitchen", timezone_name="Asia/Kolkata", currency="INR",
        weekly_budget_minor=4_500_000, enforce_budget=True,
    ))
    sunday = date(2027, 1, 10)
    monday = date(2027, 1, 11)
    app.set_availability(employee, AvailabilityInput(
        specific_date=sunday, windows=[{"start_time": "20:00", "end_time": "04:00"}],
    ))
    app.create_staffing(StaffingInput(
        specific_date=sunday, start_time=time(22), end_time=time(2), role="server", minimum_count=1,
    ))
    draft = app.create_schedule(Draft(week_start=WEEK, assignments=[shift(employee, sunday, "22:00", "02:00", monday)]))
    assert app.validate(draft.id).labor.cost_minor == 30_000
    published = app.publish(draft.id, draft.version)
    assert published.status == "published"
    with pytest.raises(DomainError) as conflict:
        app.create_schedule(Draft(week_start=monday, assignments=[shift(employee, monday, "01:00", "03:00")]))
    assert "overlap" in issue_codes(conflict)

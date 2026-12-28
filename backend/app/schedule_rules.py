from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.employees import Employee
from app.workforce_auth import DomainError, as_utc
from app.workforce_models import Availability, EmployeeRequest, Restaurant, Schedule, ShiftAssignment, StaffingRequirement
from app.workforce_schemas import AssignmentInput, AvailabilityInput, Coverage, Issue, LaborReport, ValidationReport, WeekHours, Window

DAY = timedelta(days=1)
WEEK = timedelta(days=7)


@dataclass(frozen=True)
class Shift:
    item: AssignmentInput
    wage: int


def local_time(day: date, clock, zone: ZoneInfo) -> datetime:
    wall = datetime.combine(day, clock)
    choices = {
        wall.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
        for fold in (0, 1)
    }
    valid = {choice for choice in choices if choice.astimezone(zone).replace(tzinfo=None) == wall}
    if len(valid) != 1:
        raise DomainError(f"Local time {wall.isoformat()} is ambiguous or nonexistent in {zone.key}.", 422)
    return valid.pop()


def window(day: date, hours: Window, zone: ZoneInfo) -> tuple[datetime, datetime]:
    end_day = day + DAY if hours.end_time < hours.start_time else day
    return local_time(day, hours.start_time, zone), local_time(end_day, hours.end_time, zone)


def week_interval(week: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    midnight = datetime.min.time()
    return local_time(week, midnight, zone), local_time(week + WEEK, midnight, zone)


def report_day_start(day: date, zone: ZoneInfo) -> datetime:
    # Reporting uses the day's first boundary even when a midnight clock changes.
    return datetime.combine(day, datetime.min.time(), tzinfo=zone).astimezone(timezone.utc)


def overlaps(start, end, other_start, other_end) -> bool:
    return start < other_end and other_start < end


def minutes(start, end, lower, upper) -> int:
    return max(0, int((min(end, upper) - max(start, lower)).total_seconds() // 60))


def cost(shifts: list[Shift], lower: datetime, upper: datetime) -> int:
    total = sum(
        entry.wage * minutes(entry.item.starts_at, entry.item.ends_at, lower, upper)
        for entry in shifts
    )
    return int((Decimal(total) / 60).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def stored_assignment(shift: ShiftAssignment, *, employee_id: int | None = None) -> AssignmentInput:
    return AssignmentInput(
        employee_id=employee_id or shift.employee_id,
        required_role=shift.required_role,
        starts_at=as_utc(shift.starts_at),
        ends_at=as_utc(shift.ends_at),
    )


def covers(start, end, windows) -> bool:
    cursor = start
    for lower, upper in sorted(windows):
        if lower > cursor:
            break
        cursor = max(cursor, upper)
        if cursor >= end:
            return True
    return False


def available(shift: AssignmentInput, records: list[Availability] | list[AvailabilityInput], zone: ZoneInfo) -> bool:
    first = shift.starts_at.astimezone(zone).date()
    last = (shift.ends_at - timedelta(microseconds=1)).astimezone(zone).date()
    windows = []
    day = first
    while day <= last:
        dated = [row for row in records if row.specific_date == day]
        midnight = datetime.min.time()
        lower, upper = local_time(day, midnight, zone), local_time(day + DAY, midnight, zone)
        anchors = [(day, dated or [row for row in records if row.weekday == day.weekday()])]
        if not dated:
            previous = day - DAY
            previous_dated = [row for row in records if row.specific_date == previous]
            anchors.append((previous, previous_dated or [row for row in records if row.weekday == previous.weekday()]))
        for anchor, matches in anchors:
            for row in matches:
                for hours in row.windows:
                    start, end = window(anchor, Window.model_validate(hours), zone)
                    if overlaps(start, end, lower, upper):
                        windows.append((max(start, lower), min(end, upper)))
        day += DAY
    return covers(shift.starts_at, shift.ends_at, windows)


def covered_count(shifts: list[Shift], role: str, start: datetime, end: datetime) -> int:
    events: dict[datetime, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    events[start] = defaultdict(int)
    for shift in shifts:
        item = shift.item
        if item.required_role == role and overlaps(start, end, item.starts_at, item.ends_at):
            events[max(start, item.starts_at)][item.employee_id] += 1
            events[min(end, item.ends_at)][item.employee_id] -= 1
    active: dict[int, int] = {}
    counts = []
    for when, deltas in sorted(events.items()):
        if when == end:
            break
        for employee_id, delta in deltas.items():
            count = active.get(employee_id, 0) + delta
            if count:
                active[employee_id] = count
            else:
                active.pop(employee_id, None)
        counts.append(len(active))
    return min(counts)


def evaluate(
    session: Session,
    restaurant: Restaurant,
    week: date,
    proposals: dict[int, list[AssignmentInput]],
    proposal_weeks: dict[int, date],
    *,
    saved_rates: dict[tuple[int, int], int] | None = None,
    shift_ids: dict[int, list[int]] | None = None,
) -> ValidationReport:
    tenant = restaurant.id
    zone = ZoneInfo(restaurant.timezone_name)
    lower, upper = week_interval(week, zone)
    candidate = [shift for shifts in proposals.values() for shift in shifts]
    query_lower = min([lower - WEEK, *(entry.starts_at - WEEK for entry in candidate)])
    query_upper = max([upper + WEEK, *(entry.ends_at + WEEK for entry in candidate)])
    persisted = session.scalars(
        select(ShiftAssignment).join(Schedule, ShiftAssignment.schedule_id == Schedule.id).where(
            Schedule.restaurant_id == tenant,
            Schedule.status == "published",
            Schedule.id.not_in(proposals),
            ShiftAssignment.starts_at < query_upper,
            ShiftAssignment.ends_at > query_lower,
        )
    ).all()
    saved = saved_rates or {}
    employee_ids = {item.employee_id for item in candidate}
    employees = {
        employee.id: employee for employee in session.scalars(
            select(Employee).where(Employee.restaurant_id == tenant, Employee.id.in_(employee_ids))
        )
    }
    availabilities = defaultdict(list)
    leave = defaultdict(list)
    for record in session.scalars(select(Availability).where(
        Availability.restaurant_id == tenant, Availability.employee_id.in_(employee_ids),
    )):
        availabilities[record.employee_id].append(record)
    for record in session.scalars(select(EmployeeRequest).where(
        EmployeeRequest.restaurant_id == tenant, EmployeeRequest.employee_id.in_(employee_ids),
        EmployeeRequest.status == "approved", EmployeeRequest.kind.in_(("leave", "absence")),
    )):
        leave[record.employee_id].append(record)

    issues: list[Issue] = []
    roster = [Shift(stored_assignment(row), row.wage_minor) for row in persisted]
    ids = shift_ids or {}
    employee_shifts = defaultdict(list)
    for schedule_id, items in proposals.items():
        schedule_week = proposal_weeks[schedule_id]
        for index, item in enumerate(items):
            employee_id = item.employee_id
            shift_id = ids[schedule_id][index] if schedule_id in ids else None
            origin = {"employee_id": employee_id, "shift_id": shift_id, "assignment_index": index}
            employee_shifts[employee_id].append(shift_id)
            employee = employees.get(employee_id)
            if employee is None:
                issues.append(Issue(code="employee", detail="Employee is outside the restaurant or missing.", **origin))
                continue
            if not schedule_week <= item.starts_at.astimezone(zone).date() < schedule_week + WEEK:
                issues.append(Issue(code="week", detail="Shift must start inside its schedule's local week.", **origin))
            if employee.status != "active":
                issues.append(Issue(code="inactive", detail="Employee is not active.", **origin))
            if employee.role != item.required_role:
                issues.append(Issue(code="role", detail="Employee role does not match the shift.", **origin))
            if not available(item, availabilities[employee_id], zone):
                issues.append(Issue(code="availability", detail="Shift is outside employee availability.", **origin))
            if any(overlaps(item.starts_at, item.ends_at, as_utc(row.starts_at), as_utc(row.ends_at)) for row in leave[employee_id]):
                issues.append(Issue(code="leave", detail="Shift overlaps approved leave or absence.", **origin))
            if any(
                entry.item.employee_id == employee_id
                and overlaps(item.starts_at, item.ends_at, entry.item.starts_at, entry.item.ends_at)
                for entry in roster
            ):
                issues.append(Issue(code="overlap", detail="Employee has overlapping shifts.", **origin))
            rate = saved.get((schedule_id, index), employee.hourly_wage_minor)
            roster.append(Shift(item, rate))

    touched = defaultdict(set)
    for item in candidate:
        first = item.starts_at.astimezone(zone).date()
        last = (item.ends_at - timedelta(microseconds=1)).astimezone(zone).date()
        touched[item.employee_id].update(day - timedelta(days=day.weekday()) for day in (first, last))
    affected_weeks = {week}
    weekly_minutes = []
    for employee_id, weeks in touched.items():
        affected_weeks.update(weeks)
        if employee_id not in employees:
            continue
        for touched_week in sorted(weeks):
            start, end = week_interval(touched_week, zone)
            worked = sum(
                minutes(entry.item.starts_at, entry.item.ends_at, start, end)
                for entry in roster if entry.item.employee_id == employee_id
            )
            weekly_minutes.append(WeekHours(employee_id=employee_id, week_start=touched_week, minutes=worked))
            if worked > employees[employee_id].max_weekly_hours * 60:
                for shift_id in dict.fromkeys(employee_shifts[employee_id]):
                    issues.append(Issue(code="hours", detail=f"Weekly hours exceeded for {touched_week}.", employee_id=employee_id, shift_id=shift_id))

    coverage = []
    requirements = session.scalars(select(StaffingRequirement).where(StaffingRequirement.restaurant_id == tenant))
    for requirement in requirements:
        days = [week + DAY * requirement.weekday] if requirement.weekday is not None else [requirement.specific_date]
        for day in days:
            if day is None or not week <= day < week + WEEK:
                continue
            start, end = window(day, Window(start_time=requirement.start_time, end_time=requirement.end_time), zone)
            count = covered_count(roster, requirement.role, start, end)
            coverage.append(Coverage(
                requirement_id=requirement.id, role=requirement.role, starts_at=start, ends_at=end,
                minimum_count=requirement.minimum_count, covered_count=count,
            ))
            if count < requirement.minimum_count:
                issues.append(Issue(code="coverage", detail=f"{requirement.role} coverage below minimum on {day}."))

    labor_cost = cost(roster, lower, upper)
    if restaurant.enforce_budget:
        for affected in sorted(affected_weeks):
            start, end = week_interval(affected, zone)
            if cost(roster, start, end) > restaurant.weekly_budget_minor:
                issues.append(Issue(code="budget", detail=f"Labor budget exceeded for {affected}."))
    return ValidationReport(
        valid=not issues, issues=issues, coverage=coverage, weekly_minutes=weekly_minutes,
        labor=LaborReport(
            currency=restaurant.currency, cost_minor=labor_cost, budget_minor=restaurant.weekly_budget_minor,
            remaining_minor=restaurant.weekly_budget_minor - labor_cost, budget_enforced=restaurant.enforce_budget,
            by_role_minor={
                role: cost([entry for entry in roster if entry.item.required_role == role], lower, upper)
                for role in sorted({entry.item.required_role for entry in roster})
            },
            by_day_minor={
                day: cost(roster, report_day_start(day, zone), report_day_start(day + DAY, zone))
                for day in (week + DAY * index for index in range(7))
            },
        ),
    )

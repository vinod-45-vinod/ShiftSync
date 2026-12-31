"""Populate the local Urban Kitchen demo without replacing existing records."""

import argparse
from getpass import getpass
import os
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.employees import Employee, JobRole
from app.workforce import WorkforceService
from app.workforce_auth import Actor, encode_password, verify_password
from app.workforce_models import EmployeeRequest, LoginSession, Restaurant, Schedule, User
from app.workforce_schemas import (
    PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, AssignmentInput, AvailabilityInput,
    Draft, EmployeeProfile, StaffingInput, SwapInput,
)

ROSTER = {
    JobRole.CHEF: [("Asha Rao", 265), ("Vikram Bhat", 250), ("Meera Pai", 240), ("Kabir Shah", 225)],
    JobRole.SERVER: [("Nisha Das", 185), ("Arjun Shetty", 175), ("Anaya Jain", 165), ("Rahul Reddy", 160), ("Sara Bose", 150)],
    JobRole.CASHIER: [("Tara Menon", 200), ("Kiran Nair", 185), ("Rohan Kulkarni", 175)],
    JobRole.CLEANER: [("Farah Ali", 155), ("Dev Kumar", 145), ("Leena Dsouza", 135)],
}
MANAGER_EMAIL = "manager.urban@example.com"
EMPLOYEE_EMAIL = "nisha.das@example.com"


def current_monday() -> date:
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    return today - timedelta(days=today.weekday())


def seed(sessions, week: date, manager_password: str, employee_password: str | None = None, *, once: bool = False) -> bool:
    Draft(week_start=week)
    with sessions.begin() as session:
        restaurant = session.scalar(select(Restaurant).where(Restaurant.slug == "urban-kitchen").with_for_update())
        if restaurant is None:
            raise RuntimeError("Apply the workforce migration before seeding.")
        app = WorkforceService(session, Actor(restaurant.id, "manager", "demo-seed"))
        manager = session.scalar(select(User).where(User.restaurant_id == restaurant.id, User.email == MANAGER_EMAIL))
        if once and manager is not None:
            if manager.role == "manager" and not verify_password(manager_password, manager.password_hash):
                manager.password_hash = encode_password(manager_password)
                session.execute(delete(LoginSession).where(LoginSession.user_id == manager.id))
            return False
        if manager is None:
            session.add(User(
                restaurant_id=restaurant.id, role="manager", email=MANAGER_EMAIL,
                password_hash=encode_password(manager_password),
            ))
        people = defaultdict(list)
        for role, roster in ROSTER.items():
            for index, (name, wage) in enumerate(roster):
                email = f"{name.lower().replace(' ', '.')}@example.com"
                employee = session.scalar(select(Employee).where(
                    Employee.restaurant_id == restaurant.id, Employee.email == email,
                ))
                if employee is not None:
                    people[role].append(employee.id)
                    continue
                profile = app.create_employee(EmployeeProfile(
                    name=name, email=email, role=role, hourly_wage_minor=wage * 100, max_weekly_hours=30 + (index % 3) * 4,
                ))
                app.activate_employee(profile.id)
                people[role].append(profile.id)
                for weekday in range(7):
                    app.set_availability(profile.id, AvailabilityInput(weekday=weekday, windows=[{
                        "start_time": "11:00" if (index + weekday) % 3 else "12:00",
                        "end_time": "18:00" if (index + weekday) % 2 else "22:00",
                    }]))

        if employee_password:
            employee = session.scalar(select(Employee).where(
                Employee.restaurant_id == restaurant.id, Employee.email == EMPLOYEE_EMAIL,
            ))
            if not session.scalar(select(User.id).where(User.employee_id == employee.id)):
                app.set_employee_password(employee.id, employee_password)

        zone = ZoneInfo(restaurant.timezone_name)
        assignments = []
        staffing = {(row["weekday"], row["role"], row["start_time"], row["end_time"]) for row in app.staffing()}
        for weekday in range(7):
            day = week + timedelta(days=weekday)
            for role, ids in people.items():
                required = 2 if role == JobRole.SERVER else 1
                if (weekday, role, time(12), time(18)) not in staffing:
                    app.create_staffing(StaffingInput(
                        weekday=weekday, role=role, start_time=time(12), end_time=time(18), minimum_count=required,
                    ))
                for slot in range(required):
                    assignments.append(AssignmentInput(
                        employee_id=ids[(weekday * required + slot) % len(ids)], required_role=role,
                        starts_at=datetime.combine(day, time(12), zone), ends_at=datetime.combine(day, time(18), zone),
                    ))

        if session.scalar(select(Schedule.id).where(Schedule.restaurant_id == restaurant.id, Schedule.week_start == week)):
            return False
        schedule = app.create_schedule(Draft(week_start=week, assignments=assignments))
        published = app.publish(schedule.id, schedule.version)
        first = next(row for row in published.assignments if row.required_role == JobRole.SERVER)
        occupied = {(row.employee_id, row.starts_at) for row in published.assignments}
        alternate = next(row for row in published.assignments if row.required_role == JobRole.SERVER
                         and row.employee_id != first.employee_id and row.starts_at != first.starts_at
                         and (row.employee_id, first.starts_at) not in occupied
                         and (first.employee_id, row.starts_at) not in occupied)
        session.add_all([
            EmployeeRequest(
                restaurant_id=restaurant.id, employee_id=first.employee_id, kind="leave",
                starts_at=first.starts_at, ends_at=first.ends_at, note="Family appointment",
            ),
            EmployeeRequest(
                restaurant_id=restaurant.id, employee_id=people[JobRole.CLEANER][0], kind="availability",
                payload={"weekday": 3, "specific_date": None, "windows": [{"start_time": "14:00", "end_time": "22:00"}]},
                note="Class on Thursdays",
            ),
        ])
        employee_app = WorkforceService(session, Actor(restaurant.id, "employee", "demo-seed", first.employee_id))
        employee_app.request_swap(SwapInput(own_assignment_id=first.id, colleague_assignment_id=alternate.id))
        return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--week-start", type=date.fromisoformat, default=current_monday())
    parser.add_argument("--prompt", action="store_true", help="Read the demo manager password without echoing it.")
    args = parser.parse_args()
    manager_password = getpass("Choose a demo manager password: ") if args.prompt else os.environ.get("DEMO_MANAGER_PASSWORD", "")
    employee_password = os.environ.get("DEMO_EMPLOYEE_PASSWORD")
    passwords = (manager_password, employee_password) if employee_password else (manager_password,)
    if any(not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH for password in passwords):
        parser.error(
            "Set DEMO_MANAGER_PASSWORD and, optionally, DEMO_EMPLOYEE_PASSWORD "
            f"to {PASSWORD_MIN_LENGTH}-{PASSWORD_MAX_LENGTH} characters."
        )
    engine = create_engine(Settings().database_url)
    try:
        added = seed(sessionmaker(engine), args.week_start, manager_password, employee_password)
    finally:
        engine.dispose()
    action = "created" if added else "already present"
    print(f"The Urban Kitchen schedule for {args.week_start}: {action}. Manager: {MANAGER_EMAIL}")
    if employee_password:
        print(f"Employee sign-in: {EMPLOYEE_EMAIL}")

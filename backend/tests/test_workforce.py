from datetime import date, timedelta
from secrets import token_hex

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.main import create_app
from app.seed_demo import EMPLOYEE_EMAIL, MANAGER_EMAIL, seed
from app.workforce_auth import encode_password
from app.workforce_models import LoginSession, Restaurant, User, utc_now

WEEK = date(2027, 1, 4)
API = "/api/workforce"


@pytest.fixture
def demo(settings, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(settings.database_url)
    sessions = sessionmaker(engine)
    password = token_hex(20)
    seed(sessions, WEEK, password, password)
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        yield client, sessions, password
    engine.dispose()


def login(client, email, password, slug="urban-kitchen"):
    response = client.post(API + "/auth/login", json=dict(restaurant=slug, email=email, password=password))
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def get(client, path, headers):
    response = client.get(API + path, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_password_sessions_and_tenant_isolation(demo):
    client, sessions, password = demo
    manager = login(client, MANAGER_EMAIL, password)
    employee = login(client, EMPLOYEE_EMAIL, password)
    employee_id = get(client, "/me", employee)["id"]
    assert client.get(API + "/employees", headers=employee).status_code == 403
    assert client.get(API + f"/employees/{employee_id + 1}", headers=employee).status_code == 404
    assert client.post(API + "/auth/login", json={
        "restaurant": "urban-kitchen", "email": MANAGER_EMAIL, "password": "invalid",
    }).status_code == 401

    with sessions.begin() as session:
        restaurant = Restaurant(
            name="Other Restaurant", slug="other", timezone_name="Asia/Kolkata",
            currency="INR", weekly_budget_minor=300_000,
        )
        session.add(restaurant)
        session.flush()
        session.add(User(
            restaurant_id=restaurant.id, role="manager", email=MANAGER_EMAIL,
            password_hash=encode_password(password),
        ))
    other = login(client, MANAGER_EMAIL, password, "other")
    assert get(client, "/employees", other) == []
    foreign = client.get(API + f"/employees/{employee_id}", headers=other)
    assert foreign.status_code == 404
    schedule = get(client, "/schedules", manager)[0]
    assert client.get(API + f"/schedules/{schedule['id']}", headers=other).status_code == 404
    assert get(client, "/activity", other) == []
    assert client.post(API + "/employees", headers=other, json={
        "name": "Other Nisha", "email": EMPLOYEE_EMAIL, "role": "server",
        "hourly_wage_minor": 20000, "max_weekly_hours": 30, "restaurant_id": 1,
    }).status_code == 422
    created = client.post(API + "/employees", headers=other, json={
        "name": "Other Nisha", "email": EMPLOYEE_EMAIL, "role": "server",
        "hourly_wage_minor": 20000, "max_weekly_hours": 30,
    })
    assert created.status_code == 201, created.text
    assert created.json()["id"] != employee_id
    with sessions.begin() as session:
        entries = session.scalars(select(LoginSession))
        for entry in entries:
            entry.expires_at = utc_now() - timedelta(seconds=1)
    assert client.get(API + "/dashboard", headers=manager).status_code == 401
    assert client.get(API + "/me", headers=employee).status_code == 401


def test_scheduling_costs_staffing_and_stale_proposal(demo):
    client, _, password = demo
    manager = login(client, MANAGER_EMAIL, password)
    schedule = get(client, "/schedules", manager)[0]
    schedule_id = schedule["id"]
    path = f"/schedules/{schedule_id}"
    report = get(client, path + "/validation", manager)
    assert report["valid"]
    assert 0 < report["labor"]["cost_minor"] < 4_500_000
    assert len(report["coverage"]) == 28
    assert all(row["covered_count"] >= row["minimum_count"] for row in report["coverage"])

    assignment = schedule["assignments"][0]
    candidates = get(client, path + f"/assignments/{assignment['id']}/replacements", manager)
    cheaper = next(candidate for candidate in candidates if candidate["savings_minor"] > 0)
    body = {
        "version": schedule["version"],
        "changes": [{"assignment_id": assignment["id"], "employee_id": cheaper["employee_id"]}],
    }
    preview = client.post(API + path + "/cost-preview", headers=manager, json=body).json()
    assert preview["savings_minor"] == cheaper["savings_minor"]
    first = client.post(API + path + "/proposals", headers=manager, json=body)
    second = client.post(API + path + "/proposals", headers=manager, json=body)
    assert first.status_code == second.status_code == 201
    decision = client.post(API + f"/proposals/{first.json()['id']}/decision", headers=manager, json={"approve": True})
    assert decision.status_code == 200, decision.text
    assert client.post(API + f"/proposals/{second.json()['id']}/decision", headers=manager, json={"approve": True}).status_code == 409
    after = get(client, path + "/labor", manager)
    assert after["cost_minor"] == preview["projected_cost_minor"]
    assert get(client, path, manager)["version"] == schedule["version"] + 1
    assert get(client, "/activity", manager)[0]["result"] == "approved"

    draft = client.post(API + "/schedules", headers=manager, json={"week_start": (WEEK + timedelta(days=7)).isoformat()})
    assert draft.status_code == 201, draft.text
    draft_path = API + f"/schedules/{draft.json()['id']}"
    refused = client.post(draft_path + "/publish", headers=manager, json={"version": 1})
    assert refused.status_code == 422
    assert any(issue["code"] == "coverage" for issue in refused.json()["detail"]["issues"])
    assert client.put(draft_path, headers=manager, json={"version": 9, "assignments": []}).status_code == 409


def test_employee_requests_swap_consent_and_leave_approval(demo):
    client, _, password = demo
    manager = login(client, MANAGER_EMAIL, password)
    employee = login(client, EMPLOYEE_EMAIL, password)
    employee_id = get(client, "/me", employee)["id"]
    own_schedule = get(client, "/schedules", employee)[0]
    assert all(row["employee_id"] == employee_id and row["wage_minor"] is None for row in own_schedule["assignments"])
    request_rows = get(client, "/requests", manager)
    swap = next(row for row in request_rows if row["kind"] == "swap")
    options = get(client, f"/schedules/{own_schedule['id']}/assignments/{swap['payload']['own_assignment_id']}/swap-options", employee)
    assert swap["payload"]["colleague_assignment_id"] in {row["assignment_id"] for row in options}
    assert all("employee_id" not in row and "wage_minor" not in row for row in options)
    leave = next(row for row in request_rows if row["kind"] == "leave")
    path = API + f"/requests/{swap['id']}"
    assert client.post(path + "/decision", headers=manager, json={"approve": True}).status_code == 409
    assert client.post(path + "/consent", headers=employee, json={"approve": True}).status_code == 403
    peer_id = swap["payload"]["peer_id"]
    peer = get(client, f"/employees/{peer_id}", manager)
    created = client.put(API + f"/employees/{peer_id}/password", headers=manager, json={"password": password})
    assert created.status_code == 204
    peer_headers = login(client, peer["email"], password)
    consent = client.post(path + "/consent", headers=peer_headers, json={"approve": True})
    assert consent.status_code == 200, consent.text
    decision = client.post(path + "/decision", headers=manager, json={"approve": True})
    assert decision.status_code == 200, decision.text
    after = get(client, f"/schedules/{own_schedule['id']}", manager)
    assignments = {row["id"]: row["employee_id"] for row in after["assignments"]}
    assert assignments[swap["payload"]["own_assignment_id"]] == peer_id
    assert assignments[swap["payload"]["colleague_assignment_id"]] == employee_id
    assert after["version"] == own_schedule["version"] + 1
    result = client.post(API + f"/requests/{leave['id']}/decision", headers=manager, json={"approve": True})
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "approved"
    exception = client.post(API + "/requests/availability", headers=employee, json={"weekday": 6, "windows": []})
    assert exception.status_code == 201
    approved = client.post(API + f"/requests/{exception.json()['id']}/decision", headers=manager, json={"approve": True})
    assert approved.status_code == 200
    rules = get(client, f"/employees/{employee_id}/availability", employee)
    assert next(row for row in rules if row["weekday"] == 6)["windows"] == []
    assert client.post(API + "/auth/logout", headers=peer_headers).status_code == 204
    assert client.get(API + "/me", headers=peer_headers).status_code == 401


def test_proposal_revalidates_approved_absence_without_changing_the_schedule(demo):
    client, _, password = demo
    manager = login(client, MANAGER_EMAIL, password)
    schedule = get(client, "/schedules", manager)[0]
    assignment = schedule["assignments"][0]
    path = f"/schedules/{schedule['id']}"
    candidate = get(client, path + f"/assignments/{assignment['id']}/replacements", manager)[0]
    proposal = client.post(API + path + "/proposals", headers=manager, json={
        "version": schedule["version"],
        "changes": [{"assignment_id": assignment["id"], "employee_id": candidate["employee_id"]}],
    })
    assert proposal.status_code == 201
    employee_path = f"/employees/{candidate['employee_id']}"
    candidate_profile = get(client, employee_path, manager)
    assert client.put(API + employee_path + "/password", headers=manager, json={"password": password}).status_code == 204
    employee = login(client, candidate_profile["email"], password)
    request = client.post(API + "/requests/leave", headers=employee, json={
        "kind": "absence", "starts_at": assignment["starts_at"], "ends_at": assignment["ends_at"],
    })
    assert request.status_code == 201
    assert client.post(API + f"/requests/{request.json()['id']}/decision", headers=manager, json={"approve": True}).status_code == 200
    attempt = client.post(API + f"/proposals/{proposal.json()['id']}/decision", headers=manager, json={"approve": True})
    assert attempt.status_code == 422
    assert any(issue["code"] == "leave" for issue in attempt.json()["detail"]["issues"])
    assert get(client, path, manager) == schedule
    assert get(client, path + "/proposals", manager)[0]["status"] == "pending"

from datetime import datetime, timedelta
import json

import pytest

from app.seed_demo import EMPLOYEE_EMAIL, MANAGER_EMAIL
from app.workforce_models import Restaurant, Schedule
from test_mcp_http import initialize, mcp_headers, rpc
from test_workforce import API, WEEK, demo, get, login


@pytest.fixture
def workflow(demo, settings):
    client, sessions, password = demo
    headers = mcp_headers(settings.mcp_connector_token.get_secret_value())
    initialize(client, headers)
    manager = login(client, MANAGER_EMAIL, password)
    employee = login(client, EMPLOYEE_EMAIL, password)

    def call(name, arguments=None, *, error=None):
        response = rpc(client, headers, "tools/call", {"name": name, "arguments": arguments or {}})
        assert response.status_code == 200, response.text
        result = response.json()["result"]
        if error is not None:
            assert result["isError"], result
            detail = json.loads(result["content"][0]["text"])
            assert detail["code"] == error, detail
            return detail
        assert not result.get("isError", False), result
        content = result["structuredContent"]
        return content.get("result", content)

    return client, sessions, password, headers, manager, employee, call


def revised_draft(schedule, days):
    return {
        "week_start": (WEEK + timedelta(days=days)).isoformat(),
        "assignments": [{
            "employee_id": row["employee_id"], "required_role": row["required_role"],
            **{field: (datetime.fromisoformat(row[field]) + timedelta(days=days)).isoformat()
               for field in ("starts_at", "ends_at")},
        } for row in schedule["assignments"]],
    }


def test_weekly_schedule_protocol_and_manager_publish(workflow):
    client, _, _, headers, manager, employee, call = workflow
    tools = rpc(client, headers, "tools/list").json()["result"]["tools"]
    assert {
        "list_employees", "get_scheduling_context", "get_schedule", "get_labor_costs", "list_requests",
        "find_eligible_replacements", "validate_schedule", "validate_swap", "create_employee",
        "set_employee_availability", "create_schedule_draft", "propose_shift_change", "propose_swap_approval",
    } <= {tool["name"] for tool in tools if tool["description"] and tool["inputSchema"] and tool["outputSchema"]}
    context = call("get_scheduling_context")
    assert len(context["employees"]) == 15
    assert len(context["staffing"]) == 28
    assert context["restaurant"]["weekly_budget_minor"] == 4_500_000
    assert all(row["availability"] for row in context["employees"])
    original = call("list_schedules")[0]
    assert call("get_schedule", {"schedule_id": original["id"]}) == original

    draft = revised_draft(original, 7)
    assert call("validate_schedule", {"draft": draft})["valid"]
    bad = revised_draft(original, 7)
    bad["assignments"][0]["required_role"] = "host"
    invalid = call("validate_schedule", {"draft": bad})
    assert not invalid["valid"]
    issue = next(issue for issue in invalid["issues"] if issue["assignment_index"] == 0)
    assert issue["employee_id"] == bad["assignments"][0]["employee_id"]
    failure = call("create_schedule_draft", {"draft": bad}, error="validation_failed")
    assert failure["issues"]
    inputs = {"draft": draft, "idempotency_key": "schedule-demo-1"}
    saved = call("create_schedule_draft", inputs)
    assert saved == call("create_schedule_draft", inputs)
    assert saved["status"] == "draft"
    call("create_schedule_draft", {**inputs, "draft": revised_draft(original, 14)}, error="idempotency_conflict")
    path = f"/schedules/{saved['id']}"
    assert get(client, path, manager) == saved
    assert client.get(API + path, headers=employee).status_code == 404
    call("create_schedule_draft", {"draft": draft, "schedule_id": saved["id"], "version": 2}, error="stale_version")
    assert client.post(API + path + "/publish", headers=headers, json={"version": 1}).status_code == 401
    assert client.post(API + path + "/publish", headers=manager, json={"version": 1}).json()["status"] == "published"
    own_copy = get(client, path, employee)
    me = get(client, "/me", employee)
    assert all(row["employee_id"] == me["id"] and row["wage_minor"] is None for row in own_copy["assignments"])


def test_emergency_replacement_and_labor_protocol(workflow):
    client, _, _, _, manager, _, call = workflow
    schedule = call("list_schedules")[0]
    schedule_id = schedule["id"]
    path = f"/schedules/{schedule_id}"
    labor = call("get_labor_costs", {"schedule_id": schedule_id})
    assert sum(labor["by_role_minor"].values()) == labor["cost_minor"]
    assert sum(labor["by_day_minor"].values()) == labor["cost_minor"]
    assert labor == get(client, path + "/labor", manager)
    shift = schedule["assignments"][0]
    candidates = call("find_eligible_replacements", {"schedule_id": schedule_id, "assignment_id": shift["id"]})
    candidate = next(row for row in candidates if row["savings_minor"] > 0)
    assert candidate["available"] and candidate["role"] == shift["required_role"]
    assert all(row["minutes"] > 0 for row in candidate["resulting_weekly_minutes"])
    proposal = {"version": schedule["version"], "changes": [
        {"assignment_id": shift["id"], "employee_id": candidate["employee_id"]},
    ]}
    inputs = {"schedule_id": schedule_id, "proposal": proposal}
    preview = call("preview_labor_cost", inputs)
    assert preview["validation"]["valid"] and preview["savings_minor"] == candidate["savings_minor"]

    draft = revised_draft(schedule, 7)
    saved = call("create_schedule_draft", {"draft": draft})
    draft["assignments"][0]["employee_id"] = candidate["employee_id"]
    revised = call("create_schedule_draft", {"draft": draft, "schedule_id": saved["id"], "version": saved["version"]})
    assert revised["version"] == saved["version"] + 1 and revised["status"] == "draft"
    assert call("get_labor_costs", {"schedule_id": revised["id"]})["cost_minor"] == preview["projected_cost_minor"]

    saved_proposal = call("propose_shift_change", {**inputs, "idempotency_key": "replace-shift-1"})
    assert saved_proposal["status"] == "pending"
    assert saved_proposal == call("propose_shift_change", {**inputs, "idempotency_key": "replace-shift-1"})
    assert get(client, path, manager) == schedule
    decision = client.post(API + f"/proposals/{saved_proposal['id']}/decision", headers=manager, json={"approve": True})
    assert decision.status_code == 200, decision.text
    assert call("get_labor_costs", {"schedule_id": schedule_id})["cost_minor"] == preview["projected_cost_minor"]
    call("propose_shift_change", inputs, error="stale_version")


def test_consent_and_swap_recommendation_protocol(workflow):
    client, _, password, _, manager, employee, call = workflow
    swap = call("list_requests", {"kind": "swap"})[0]
    request_id = swap["id"]
    request_path = API + f"/requests/{request_id}"
    call("validate_swap", {"request_id": request_id}, error="conflict")
    call("propose_swap_approval", {"request_id": request_id}, error="conflict")
    peer_id = swap["payload"]["peer_id"]
    peer = get(client, f"/employees/{peer_id}", manager)
    assert client.put(API + f"/employees/{peer_id}/password", headers=manager, json={"password": password}).status_code == 204
    assert client.post(request_path + "/decision", headers=employee, json={"approve": True}).status_code == 403
    consent = client.post(request_path + "/consent", headers=login(client, peer["email"], password), json={"approve": True})
    assert consent.status_code == 200, consent.text
    result = call("validate_swap", {"request_id": request_id})
    assert result["valid"] and len(result["replacements"]) == 2
    original = call("list_schedules")[0]
    pending = call("propose_swap_approval", {"request_id": request_id, "note": "Both assignments pass validation."})
    assert pending["status"] == "pending" and pending["payload"]["mcp_recommendation"]["note"]
    assert call("get_schedule", {"schedule_id": original["id"]}) == original
    assert client.post(request_path + "/decision", headers=manager, json={"approve": True}).status_code == 200
    revised = call("get_schedule", {"schedule_id": original["id"]})
    assert revised["version"] == original["version"] + 1
    rows = {str(row["id"]): row["employee_id"] for row in revised["assignments"]}
    assert {shift_id: rows[shift_id] for shift_id in result["replacements"]} == result["replacements"]


def test_onboarding_and_availability_protocol(workflow):
    client, _, _, _, manager, _, call = workflow
    details = {"name": "River Demo", "email": "river@example.com", "role": "server",
               "hourly_wage_minor": 18000, "idempotency_key": "demo-employee-1"}
    profile = call("create_employee", details)
    assert profile["status"] == "draft"
    assert profile == call("create_employee", details)
    assert profile in call("list_employees")
    path = f"/employees/{profile['id']}"
    assert get(client, path, manager)["hourly_wage_minor"] == 18000
    rule = {"weekday": 0, "windows": [{"start_time": "09:00", "end_time": "18:00"}]}
    arguments = {"employee_id": profile["id"], "availability": rule}
    assert call("set_employee_availability", arguments)["status"] == "draft"
    assert get(client, path + "/availability", manager)[0]["weekday"] == 0
    assert client.post(API + path + "/approve", headers=manager).status_code == 200
    args = {**arguments, "availability": {"weekday": 0, "windows": []}}
    pending = call("set_employee_availability", args)
    assert pending["status"] == "pending"
    assert get(client, path + "/availability", manager)[0]["windows"]
    listed = call("list_requests", {"kind": "availability"})
    assert any(row["id"] == pending["request_id"] for row in listed)
    decision = client.post(API + f"/requests/{pending['request_id']}/decision", headers=manager, json={"approve": True})
    assert decision.status_code == 200, decision.text
    assert get(client, path + "/availability", manager)[0]["windows"] == []


def test_leave_affected_shifts_and_isolation(workflow, monkeypatch):
    client, sessions, _, _, manager, employee, call = workflow
    schedule = call("list_schedules")[0]
    shift = get(client, f"/schedules/{schedule['id']}", employee)["assignments"][0]
    monkeypatch.setattr("app.workforce.utc_now", lambda: datetime.fromisoformat("2027-01-01T00:00:00+00:00"))
    change = call("set_employee_availability", {
        "employee_id": shift["employee_id"], "availability": {
            "specific_date": datetime.fromisoformat(shift["starts_at"]).date().isoformat(), "windows": [],
        },
    })
    pending = next(row for row in call("list_requests", {"kind": "availability"}) if row["id"] == change["request_id"])
    assert shift["id"] in {row["shift_id"] for row in pending["affected_shifts"]}
    request = client.post(API + "/requests/leave", headers=employee, json={
        "kind": "leave", "starts_at": shift["starts_at"], "ends_at": shift["ends_at"],
    })
    assert request.status_code == 201, request.text
    request_id = request.json()["id"]
    leave = next(row for row in call("list_requests", {"kind": "leave"}) if row["id"] == request_id)
    assert shift["id"] in {row["shift_id"] for row in leave["affected_shifts"]}

    decision = client.post(API + f"/requests/{request_id}/decision", headers=manager, json={"approve": True})
    assert decision.status_code == 200, decision.text
    assert request_id in {row["id"] for row in call("get_scheduling_context")["approved_absences"]}
    issues = call("validate_schedule", {"schedule_id": schedule["id"]})["issues"]
    assert any(issue["code"] == "leave" and issue["shift_id"] == shift["id"] for issue in issues)
    inputs = {"schedule_id": schedule["id"], "assignment_id": shift["id"]}
    candidate = call("find_eligible_replacements", inputs)[0]
    replacement = call("propose_shift_change", {"schedule_id": schedule["id"], "proposal": {
        "version": schedule["version"], "changes": [{"assignment_id": shift["id"], "employee_id": candidate["employee_id"]}],
    }})
    assert client.post(API + f"/proposals/{replacement['id']}/decision", headers=manager, json={"approve": True}).status_code == 200
    assert call("validate_schedule", {"schedule_id": schedule["id"]})["valid"]

    with sessions.begin() as session:
        tenant = Restaurant(name="Other", slug="other", timezone_name="Asia/Kolkata", currency="INR", weekly_budget_minor=0)
        session.add(tenant)
        session.flush()
        record = Schedule(restaurant_id=tenant.id, week_start=WEEK)
        session.add(record)
        session.flush()
        record_id = record.id
    call("get_schedule", {"schedule_id": record_id}, error="not_found")
    call("get_schedule", {"schedule_id": -1}, error="invalid_input")
    assert any(event["source"] == "mcp" and event["operation"] == "propose_shift_change" and event["result"] == "success"
               for event in get(client, "/activity", manager))


def test_validation_does_not_echo_rejected_password(workflow):
    client, _, _, _, manager, _, _ = workflow
    response = client.post(API + "/auth/login", json={"restaurant": "urban-kitchen", "email": MANAGER_EMAIL,
                                                     "password": {"value": "example-sensitive-value"}})
    assert response.status_code == 422
    assert "example-sensitive-value" not in response.text
    preflight = client.options(API + "/employees", headers={
        "Origin": "https://untrusted.example", "Access-Control-Request-Method": "GET",
        "Authorization": manager["Authorization"],
    })
    assert "access-control-allow-origin" not in preflight.headers

"""Browser and live MCP smoke test against a fresh, disposable demo database."""

import asyncio
import os
import re
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from functools import partial
from secrets import token_hex
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep

sys.path.append(str(Path(sys.base_prefix) / "Lib" / "site-packages"))
from alembic import command
from alembic.config import Config
from playwright.sync_api import sync_playwright, expect
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import uvicorn
import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from app.config import Settings
from app.main import create_app
from app.seed_demo import EMPLOYEE_EMAIL, MANAGER_EMAIL, current_monday, seed
from verify_local import main as mcp_verify

async def tool(origin, settings, name, arguments):
    transport = StreamableHttpTransport(
        origin + "/mcp", auth=settings.mcp_connector_token.get_secret_value(),
        httpx_client_factory=partial(httpx.AsyncClient, trust_env=False),
    )
    async with Client(transport, timeout=10) as client:
        return (await client.call_tool(name, arguments)).structured_content


def call_tool(origin, settings, name, arguments):
    # Playwright's synchronous API owns the event loop on the browser thread.
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, tool(origin, settings, name, arguments)).result()


def sign_in(page, email, password):
    page.get_by_label("Restaurant slug").fill("urban-kitchen")
    page.get_by_label("Email", exact=True).fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Sign in", exact=True).click()


week = current_monday()
manager_password = token_hex(16)
staff_password = token_hex(16)
with TemporaryDirectory() as tmp, socket.socket() as listener:
    os.environ["DATABASE_URL"] = f"sqlite:///{(Path(tmp) / 'browser.db').as_posix()}"
    settings = Settings(manager_token=token_hex(32), mcp_connector_token=token_hex(32), mcp_read_token=token_hex(32))
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(settings.database_url)
    seed(sessionmaker(engine), week, manager_password, staff_password)
    engine.dispose()
    listener.bind(("127.0.0.1", 0))
    origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(create_app(settings), log_level="critical"))
    worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    worker.start()
    try:
        for _ in range(120):
            if server.started or not worker.is_alive():
                break
            sleep(.05)
        assert server.started
        draft = asyncio.run(mcp_verify(origin, settings))
        with sync_playwright() as p:
            browser = p.chromium.launch(
                executable_path=os.environ.get("SHIFTSYNC_CHROME_PATH"),
                args=[
                    "--disable-background-networking", "--disable-breakpad",
                    "--no-proxy-server",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                ],
            )
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            customer = browser.new_page()
            customer.goto(origin)
            screenshot_dir = os.environ.get("SHIFTSYNC_SCREENSHOT_DIR")
            if screenshot_dir:
                screenshot_path = Path(screenshot_dir)
                screenshot_path.mkdir(parents=True, exist_ok=True)
                customer.get_by_role("heading", name="Restaurant schedules your team can count on.").wait_for()
                customer.screenshot(path=screenshot_path / "landing.png")
            customer.get_by_role("button", name="Sign Up").click()
            customer.get_by_label("Your name").fill("Example Owner")
            customer.get_by_label("Restaurant name").fill("Second Kitchen")
            customer.get_by_label("Email", exact=True).fill("browser-owner@example.com")
            customer.get_by_label("Password", exact=True).fill(manager_password)
            customer.get_by_role("button", name="Create workspace").click()
            expect(customer.get_by_role("heading", name="Getting started")).to_be_visible()
            customer_nav = customer.get_by_role("navigation", name="Manager navigation")
            customer_nav.get_by_role("button", name="Settings", exact=True).click()
            customer.get_by_role("button", name="Generate key").click()
            expect(customer.get_by_label("Claude API key")).to_have_value(re.compile("^ssm_"))
            customer_nav.get_by_role("button", name="Employees", exact=True).click()
            customer.get_by_role("button", name="Add employee").click()
            customer.get_by_label("Full name").fill("Example Employee")
            customer.get_by_label("Work email").fill("browser-employee@example.com")
            customer.get_by_role("button", name="Create draft").click()
            customer.get_by_role("button", name="Activate profile").click()
            customer.get_by_role("button", name="Create invitation").click()
            link = customer.get_by_label("Employee invitation link")
            expect(link).to_be_visible()
            invitee = browser.new_page()
            invitee.goto(link.input_value())
            invitee.get_by_label("Password", exact=True).fill(staff_password)
            invitee.get_by_role("button", name="Create my login").click()
            expect(invitee.get_by_role("heading", name="Employee portal")).to_be_visible()
            invitee.reload()
            expect(invitee.get_by_role("heading", name="Employee portal")).to_be_visible()
            invitee.close()
            customer.close()
            print("PASS public signup, manager key generation and employee invitation", flush=True)
            page.goto(origin)
            page.get_by_role("button", name="Try Demo").click()
            expect(page.get_by_label("Password", exact=True)).to_have_value("manager")
            sign_in(page, MANAGER_EMAIL, manager_password)
            expect(page.get_by_role("heading", name="Operations dashboard")).to_be_visible()
            expect(page.locator(".recharts-responsive-container")).to_be_visible()
            expect(page.get_by_text("38,610", exact=False).first).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            if screenshot_dir:
                page.screenshot(path=screenshot_path / "manager-dashboard.png")
            print("PASS desktop dashboard, real Recharts and overview metrics", flush=True)
            nav = page.get_by_role("navigation", name="Manager navigation")
            nav.get_by_role("button", name="Employees", exact=True).click()
            page.get_by_label("Search employees").fill(draft.email)
            row = page.get_by_role("row").filter(has_text=draft.email)
            expect(row).to_be_visible()
            row.get_by_role("button", name="Details").click()
            page.get_by_role("button", name="Activate profile").click()
            expect(page.get_by_text("Employee activated.", exact=True)).to_be_visible()
            page.get_by_label("Hourly wage (INR)").fill("175")
            page.get_by_role("button", name="Save employee").click()
            expect(page.get_by_text("Employee details saved.", exact=True)).to_be_visible()
            page.get_by_role("button", name="Add availability", exact=True).click()
            page.get_by_role("button", name="Save availability").click()
            expect(page.get_by_text("Availability updated.", exact=True)).to_be_visible()
            page.get_by_role("button", name="Close panel").click()
            page.reload()
            page.get_by_label("Search employees").fill(draft.email)
            page.get_by_role("row").filter(has_text=draft.email).get_by_role("button", name="Details").click()
            expect(page.get_by_label("Hourly wage (INR)")).to_have_value("175")
            page.get_by_role("button", name="Close panel").click()
            print("PASS MCP draft review, employee activation, wage and availability edits", flush=True)
            nav.get_by_role("button", name="Schedule", exact=True).click()
            page.get_by_role("button", name="Next week").click()
            page.reload()
            expect(page.get_by_role("heading", name="Weekly schedule")).to_be_visible()
            assert str(week + timedelta(days=7)) in page.url
            page.get_by_role("button", name="Create draft").click()
            expect(page.get_by_text("Weekly draft created.", exact=True)).to_be_visible()
            page.get_by_role("button", name="Add shift", exact=True).click()
            panel = page.get_by_role("dialog", name="Add shift")
            panel.get_by_label("Assign to employee").select_option(label="Nisha Das · Server")
            panel.get_by_label("Shift starts", exact=False).fill(f"{week + timedelta(days=7)}T12:00")
            panel.get_by_label("Shift ends", exact=False).fill(f"{week + timedelta(days=7)}T17:00")
            panel.get_by_role("button", name="Save draft shift").click()
            expect(page.get_by_text("Draft shift saved.", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="Edit shift for Nisha Das", exact=False)).to_be_visible()
            api = origin + "/api/workforce"
            with httpx.Client(trust_env=False) as http:
                response = http.post(api + "/auth/login", json={"restaurant":"urban-kitchen","email":MANAGER_EMAIL,"password":manager_password}).raise_for_status().json()
                headers = {"Authorization": "Bearer " + response["access_token"]}
                schedules = http.get(api + "/schedules", headers=headers).raise_for_status().json()
                current = next(item for item in schedules if item["status"] == "published")
                next_draft = next(item for item in schedules if item["status"] == "draft")
                fields = []
                for item in current["assignments"]:
                    shift = {key: item[key] for key in ("employee_id", "required_role", "starts_at", "ends_at")}
                    for key in ("starts_at","ends_at"):
                        shift[key] = (datetime.fromisoformat(shift[key].replace("Z","+00:00")) + timedelta(days=7)).isoformat()
                    fields.append(shift)
                revised = call_tool(origin, settings, "create_schedule_draft", {
                    "schedule_id": next_draft["id"], "version": next_draft["version"],
                    "draft": {"week_start": next_draft["week_start"], "assignments": fields},
                })
                assert revised["status"] == "draft" and revised["version"] == next_draft["version"] + 1
            expect(page.get_by_text("No scheduling issues found.", exact=True)).to_be_visible(timeout=25000)
            waiting_employee = browser.new_page()
            waiting_employee.goto(origin + "/?view=workforce&week=" + str(week + timedelta(days=7)))
            sign_in(waiting_employee, EMPLOYEE_EMAIL, staff_password)
            employee_week = waiting_employee.get_by_role("region", name="Published weekly schedule")
            expect(employee_week.get_by_text("No published shift", exact=True)).to_have_count(7)
            page.bring_to_front()
            page.get_by_role("button", name="Approve and publish", exact=True).click()
            expect(page.get_by_text("Weekly schedule published.", exact=True)).to_be_visible()
            waiting_employee.bring_to_front()
            expect(employee_week.get_by_role("button", name="Request swap").first).to_be_visible(timeout=8000)
            waiting_employee.close()
            print("PASS polling refreshed the roster and the manager published the validated week", flush=True)
            page.get_by_role("button", name="Previous week").click()
            print("PASS seven-day calendar creates a weekly draft and saves a manual assignment", flush=True)
            swap = call_tool(origin, settings, "list_requests", {"kind": "swap"})["result"][0]
            peer_id = swap["payload"]["peer_id"]
            with httpx.Client(trust_env=False) as http:
                peer = http.get(api + f"/employees/{peer_id}", headers=headers).raise_for_status().json()
                http.put(api + f"/employees/{peer_id}/password", headers=headers,
                         json={"password": staff_password}).raise_for_status()
            colleague = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            colleague.goto(origin + "/?view=workforce")
            sign_in(colleague, peer["email"], staff_password)
            colleague.get_by_role("button", name="Requests", exact=True).click()
            colleague.get_by_role("button", name="Accept swap", exact=True).click()
            expect(colleague.get_by_text("Awaiting manager approval", exact=True)).to_be_visible()
            note = "Both shifts pass live MCP validation."
            recommendation = call_tool(origin, settings, "propose_swap_approval", {
                "request_id": swap["id"], "note": note,
            })
            assert recommendation["status"] == "pending"
            colleague.close()
            page.bring_to_front()
            nav.get_by_role("button", name="Requests", exact=True).click()
            request = page.locator("li").filter(has_text=note)
            expect(request).to_be_visible(timeout=25000)
            request.get_by_role("button", name="Approve", exact=True).click()
            expect(page.get_by_text("Request approved.", exact=True)).to_be_visible()
            print("PASS mobile colleague consent, MCP swap recommendation and manager approval", flush=True)

            nav.get_by_role("button", name="Labor costs", exact=True).click()
            expect(page.get_by_role("heading", name="Daily labor expenses")).to_be_visible()
            selector = page.get_by_label("Assignment", exact=True)
            selector.select_option(index=1)
            page.get_by_role("button", name="Compare", exact=True).first.click()
            expect(page.get_by_text("Original", exact=False)).to_be_visible()
            schedule = call_tool(origin, settings, "get_schedule", {"schedule_id": current["id"]})
            assignment_id = schedule["assignments"][0]["id"]
            candidates = call_tool(origin, settings, "find_eligible_replacements", {
                "schedule_id": schedule["id"], "assignment_id": assignment_id,
            })["result"]
            proposal = call_tool(origin, settings, "propose_shift_change", {
                "schedule_id": schedule["id"], "proposal": {"version": schedule["version"], "changes": [
                    {"assignment_id": assignment_id, "employee_id": candidates[0]["employee_id"]},
                ]},
            })
            assert proposal["status"] == "pending"
            nav.get_by_role("button", name="Requests", exact=True).click()
            proposals = page.get_by_role("region", name="Schedule proposals")
            proposals.get_by_role("button", name="Approve", exact=True).click()
            expect(page.get_by_text("Proposal approved and the schedule updated.", exact=True)).to_be_visible()
            print("PASS labor breakdown, real replacement preview, and manager proposal approval", flush=True)

            nav.get_by_role("button", name="MCP activity", exact=True).click()
            expect(page.get_by_text("create_employee", exact=True).first).to_be_visible()
            page.get_by_label("Filter MCP results").select_option("failure")
            expect(page.get_by_text("failure", exact=True).first).to_be_visible()
            nav.get_by_role("button", name="Settings", exact=True).click()
            page.get_by_label("Weekly labor budget").fill("46000")
            page.get_by_role("button", name="Save restaurant settings").click()
            expect(page.get_by_text("Restaurant settings saved.", exact=True)).to_be_visible()
            page.get_by_role("button", name="Add requirement").click()
            page.get_by_role("button", name="Save requirement").click()
            expect(page.get_by_text("Staffing requirement added.", exact=True)).to_be_visible()
            print("PASS stored MCP failure log, restaurant budget and staffing settings", flush=True)
            mobile_manager = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, device_scale_factor=1, has_touch=True)
            mobile_manager.goto(origin + "/?view=workforce")
            sign_in(mobile_manager, MANAGER_EMAIL, manager_password)
            mobile_manager.get_by_role("button", name="Open navigation").click()
            mobile_manager.get_by_role("navigation", name="Manager navigation").get_by_role("button", name="Schedule", exact=True).click()
            expect(mobile_manager.get_by_role("heading", name="Weekly schedule")).to_be_visible()
            assert mobile_manager.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            print("PASS mobile manager menu and locally scrolling calendar", flush=True)
            staff = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, device_scale_factor=1, has_touch=True)
            staff.goto(origin + "/?view=workforce&page=settings")
            sign_in(staff, EMPLOYEE_EMAIL, staff_password)
            expect(staff.get_by_role("heading", name="Employee portal")).to_be_visible()
            staff.get_by_role("button", name="Next week").click()
            staff.reload()
            expect(staff.get_by_role("heading", name="Employee portal")).to_be_visible()
            assert str(week + timedelta(days=7)) in staff.url
            staff.get_by_role("button", name="Previous week").click()
            assert not staff.get_by_role("navigation", name="Manager navigation").count()
            assert staff.evaluate("document.documentElement.scrollWidth === window.innerWidth")
            staff.get_by_role("button", name="Request swap", exact=True).first.click()
            staff.get_by_label("Colleague shift").select_option(index=1)
            staff.get_by_role("button", name="Send swap request", exact=True).click()
            expect(staff.get_by_text("Swap request sent for colleague consent.", exact=True)).to_be_visible()
            staff.get_by_role("button", name="Requests", exact=True).click()
            staff.get_by_label("Starts (Asia/Kolkata)").fill(f"{week + timedelta(days=10)}T09:00")
            staff.get_by_label("Ends (Asia/Kolkata)").fill(f"{week + timedelta(days=10)}T12:00")
            staff.get_by_label("Note", exact=True).fill("QA browser check")
            staff.get_by_role("button", name="Submit request", exact=True).click()
            expect(staff.get_by_text("QA browser check", exact=True)).to_be_visible()
            staff.get_by_role("button", name="Availability", exact=True).click()
            staff.get_by_role("button", name="Edit", exact=True).first.click()
            staff.get_by_role("button", name="Request change", exact=True).click()
            expect(staff.get_by_text("Availability change sent for approval.", exact=True)).to_be_visible()
            page.bring_to_front()
            nav.get_by_role("button", name="Requests", exact=True).click()
            expect(page.get_by_text("QA browser check", exact=True)).to_be_visible(timeout=25000)
            availability_request = page.locator("li").filter(has_text="Availability change").filter(has_text="Nisha Das")
            expect(availability_request).to_be_visible(timeout=25000)
            nav.get_by_role("button", name="Schedule", exact=True).click()
            expect(page.get_by_role("heading", name="Weekly schedule")).to_be_visible()
            page.get_by_role("button", name="Sign out", exact=True).click()
            expect(page).to_have_url(origin + "/")
            expect(page.get_by_role("button", name="Try Demo", exact=True)).to_be_visible()
            staff.get_by_role("button", name="Sign out", exact=True).click()
            expect(staff).to_have_url(origin + "/")
            expect(staff.get_by_role("button", name="Try Demo", exact=True)).to_be_visible()
            staff.reload()
            expect(staff.get_by_role("button", name="Try Demo", exact=True)).to_be_visible()
            assert not errors, errors
            print("PASS mobile employee role guard, published shifts, leave and availability requests", flush=True)
            browser.close()
    finally:
        server.should_exit = True
        worker.join(timeout=8)

# ShiftSync

ShiftSync helps independent restaurants with 10–50 employees plan coverage, handle last-minute staffing changes and see labor costs before publishing. Managers can build rosters manually or connect Claude to prepare drafts. ShiftSync stores the roster, validates business rules and publishes it to an employee portal after manager approval. Claude runs externally using the customer’s account.

| Workflow | How it works |
| --- | --- |
| Weekly scheduling | Build a draft from availability, staffing requirements and budget. Review, edit and publish it as manager. |
| Emergency replacement | Find eligible replacements and review draft changes against schedule, role, absence and hours constraints. |
| Labor budget optimization | Compare candidate costs and coverage, with costs stored in integer currency minor units. |
| Shift swaps | Employees request swaps. The colleague consents, then the manager reviews and decides. |
| Employee onboarding | Create or review a draft, activate it and issue a single-use invitation. |
| Leave and availability | Employees send requests, managers review them, and planning reflects approved decisions. |

## Screenshots

The screenshots show the local build with fictional data.

![ShiftSync landing page](docs/screenshots/landing.png)

![ShiftSync manager dashboard](docs/screenshots/manager-dashboard.png)

## Architecture and database

React, TypeScript, Vite, Tailwind, Lucide and Recharts form the frontend. The Python modular monolith uses FastAPI for REST, FastMCP Streamable HTTP for Claude, SQLAlchemy for data access and Alembic for schema changes. PostgreSQL is the deployment database. SQLite is available for local checks. Pytest covers API and MCP behavior, and Playwright exercises the browser.

Restaurant is the tenant boundary. Users, sessions, employee profiles, availability, staffing rules, schedules, shift assignments, requests, proposals and audit records support workforce operations. Customer connector credentials and employee invitations store token digests and expirations. MCP and REST use the same services for scheduling validation, and MCP writes are limited to drafts and recommendations. See [architecture](docs/ARCHITECTURE.md) and the [tool catalog](docs/MCP_TOOLS.md).

## Start locally

Use Python 3.12 and Node 20 or newer. In PowerShell from the repository root:

```powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
Copy-Item .env.example .env
Push-Location frontend
npm ci
npm run build
Pop-Location
```

For a disposable local database, add `DATABASE_URL=sqlite:///./shiftsync.db` to the environment when running from `backend`. Configure the distinct random secrets required by `.env.example`. For PostgreSQL, configure the example URL and password and start `docker compose up -d --wait db` first.

```powershell
Set-Location backend
& ..\.venv\Scripts\python.exe -m alembic upgrade head
& ..\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

Open [local ShiftSync](http://127.0.0.1:8000/). To seed the optional demo, run `python -m app.seed_demo --prompt` from `backend` with the environment activated. Set `DEMO_EMPLOYEE_PASSWORD` privately before the first seed if testing employee login.

## Customer and employee setup

1. Choose **Sign Up** and enter your name, email, password and restaurant name. New passwords must be at least six characters. Lowercase-only, uppercase-only, and numbers-only passwords are accepted. Keep the workspace slug shown in the getting-started section for future logins. The new workspace starts empty. India's timezone and INR are editable defaults.
2. Configure settings and staffing, add and activate employees, and set availability. The schedule can be managed manually from the dashboard.
3. In an active employee’s details, choose **Create invitation** and copy the link. The employee opens it and sets a password. New invitations supersede prior links. Each link expires in 48 hours and can be used once.
4. In **Settings → Connect Claude**, copy the MCP URL and generate a workspace key. In Claude open **Connectors**, add a custom Web connector, choose **API key** and **Authorization: Bearer**, and paste the key. Enable it in the chat and ask “Use ShiftSync to list employees in my restaurant.” Keys can be replaced or revoked and expire after 90 days. See [Claude setup](docs/CLAUDE_SETUP.md).

## Hosting and evaluator demo

Render serves the application and MCP over HTTPS, with Supabase PostgreSQL. Deployment uses the existing GitHub repository and Docker Blueprint. The optional Vercel split deployment remains documented. Back up production before changing the deployed revision. See the [deployment runbook](docs/DEPLOYMENT.md).

Render lists `c969791` as the last successful hosted revision. The latest [readiness](https://shiftsync-jhrm.onrender.com/health/ready) checks on 29 December 2026 returned HTTP 502. The self-service upgrade still requires a production backup, deployment and live verification. For the Volopay evaluator, prepare temporary access to the fictional restaurant `urban-kitchen` using the local `SUBMISSION.md`.

## Known limitations

Authentication requires the workspace slug. The production demo is a shared fictional workspace with credentials distributed privately. There is no email delivery, self-service password recovery, billing, or internal AI inference. Signup and login have a basic process-local throttle. The free hosting tier can have a cold start. Claude’s bearer-key support is documented, and the upgraded deployment still needs its live Claude test.

## Assignment materials

The local checkout keeps `FOUNDER_PITCH.md`, `DEMO_SCRIPT.md`, `BUSINESS_MODEL.md`, and `SUBMISSION.md` outside Git. See the [measured test report](docs/TEST_REPORT.md) for verification results.

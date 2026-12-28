# ShiftSync

ShiftSync is a restaurant workforce management SaaS for teams of 10–50. In Phase 2, an external Claude connector can create a draft employee through MCP. A manager can open the directory and edit the profile. ShiftSync handles validation and storage.

## Start locally on Windows

Use PowerShell 7, Python 3.12, Node 20 or newer, and Docker Desktop with the Linux engine running. Open PowerShell in the project root. To initialize Git outside the restricted session, run `git init -b main`.

~~~powershell
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
Push-Location frontend
npm install
Pop-Location

# Run this block once for a new database.
$dbPassword = python -c "import secrets; print(secrets.token_hex(24))"
$managerToken = python -c "import secrets; print(secrets.token_hex(32))"
$connectorToken = python -c "import secrets; print(secrets.token_hex(32))"
$readToken = python -c "import secrets; print(secrets.token_hex(32))"
@"
DATABASE_URL=postgresql+psycopg://shiftsync:$dbPassword@127.0.0.1:5432/shiftsync
POSTGRES_PASSWORD=$dbPassword
MANAGER_TOKEN=$managerToken
MCP_CONNECTOR_TOKEN=$connectorToken
MCP_READ_TOKEN=$readToken
"@ | Set-Content -Encoding utf8NoBOM .env

docker compose up -d --wait db
Push-Location backend
& ..\.venv\Scripts\python.exe -m alembic upgrade head
& ..\.venv\Scripts\python.exe -m pytest -q
& ..\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
~~~

Keep `.env` private. Reuse it on subsequent runs so the password matches the existing database volume. For a local SQLite smoke test without Docker, set `DATABASE_URL=sqlite:///./shiftsync.db` and run Alembic and Uvicorn from `backend`.

In a second PowerShell window at the project root:

~~~powershell
Invoke-RestMethod http://127.0.0.1:8000/health/live
Invoke-RestMethod http://127.0.0.1:8000/health/ready
Set-Location frontend
npm run dev
~~~

Open [the local workspace](http://127.0.0.1:5173/) and sign in with a workforce account. Vite proxies REST to port 8000. Run `npm run build` from `frontend` to type-check and compile. The original [manager token directory](http://127.0.0.1:5173/?view=directory) and [employee token portal](http://127.0.0.1:5173/?view=employee) are still available.

## Verify the employee workflow

### Latest local PostgreSQL verification

The Windows CMD run confirmed the following on the local PostgreSQL-backed app:

| Check | Result |
| --- | --- |
| PostgreSQL tests | 13 passed with one non-blocking warning |
| Alembic | `0003_workforce` is the current revision and head |
| Demo seed | The Urban Kitchen seeded successfully |
| Backend | Running at [http://127.0.0.1:8000](http://127.0.0.1:8000) during verification. Health and readiness passed. |
| MCP authorization | Anonymous and invalid requests were rejected. The read-only credential could not create an employee. |
| MCP discovery and persistence | Initialization and tool discovery passed. `create_employee` created a draft that both `list_employees` and manager REST retrieved. |
| Test draft | `shiftsync-smoke-fbb4801fb93c@example.com` |

Render sign-in is complete. Deployment, the public HTTPS MCP endpoint, and Claude onboarding verification are pending.

### Reproduce the checks

The Pytest protocol test sends JSON-RPC through the mounted Streamable HTTP route. It checks initialization, tool discovery, draft creation, scope checks, duplicate rejection, REST edits, and persistence after an app restart.

By default, Pytest uses SQLite fixtures. To repeat the PostgreSQL suite from CMD, use the project root and its existing `.env`:

~~~cmd
call .venv\Scripts\activate.bat
docker compose up -d --wait db
cd backend
python -m alembic upgrade head
python -m alembic current
python -m pytest -v --postgres
cd ..
~~~

The PostgreSQL suite creates and drops only its own uniquely named test schemas. It preserves the application's schema and records.

With the built frontend and healthy Docker database, run `python backend\verify_postgres.py` from the project root in the activated virtual environment. This applies migrations, starts a temporary loopback app, checks the MCP draft workflow, and confirms a REST edit through a fresh PostgreSQL connection. It leaves one fictional draft in the database. Use the browser steps below to verify the interactive directory.

With Uvicorn running and a local test database configured, run the FastMCP client in a separate PowerShell window from the project root:

~~~powershell
Push-Location backend
& ..\.venv\Scripts\python.exe verify_local.py
Pop-Location
~~~

The script creates a draft with a unique test email and prints the address. In the directory, open that draft, change its job role, save, and refresh the directory. Confirm the new role persists.

For a live manual check, run `npx @modelcontextprotocol/inspector` and choose Streamable HTTP at `http://127.0.0.1:8000/mcp`. Configure the Authorization bearer token from `MCP_CONNECTOR_TOKEN`. Call `create_employee` with:

~~~json
{"name":"Sam Rivera","email":"sam@example.com","role":"server"}
~~~

Call `list_employees`, refresh the directory, and edit Sam's name or job role. Save and refresh to confirm the change. To view the stored record from PowerShell, use the manager token in a request header:

~~~powershell
$managerToken = (Get-Content .env | Where-Object { $_.StartsWith('MANAGER_TOKEN=') }).Substring('MANAGER_TOKEN='.Length)
Invoke-RestMethod http://127.0.0.1:8000/api/employees -Headers @{Authorization = "Bearer $managerToken"}
~~~

Missing or invalid credentials receive HTTP 401. The optional read-only MCP credential can list employees and receives an MCP tool error when it tries to create a draft. The browser keeps the manager token in memory for the current page session.

## Employee onboarding

Run Alembic upgrade before using manager approval on an existing database. In the directory, choose **Approve** for a draft, then **Approve and issue token**. Share the displayed token privately with the employee. They can select **Employee portal** and sign in with that token to see their own profile. Use **Access** on an active profile to issue a replacement token or revoke portal access.

## Workforce backend and demo

From the project root in PowerShell, start PostgreSQL, apply the migration and seed The Urban Kitchen. The seed is repeatable and does not replace existing passwords or schedules. Set the optional `DEMO_EMPLOYEE_PASSWORD` to enable password login for `nisha.das@example.com`.

~~~powershell
docker compose up -d --wait db
Push-Location backend
$password = Read-Host 'Demo manager password (at least 12 characters)' -AsSecureString
$env:DEMO_MANAGER_PASSWORD = [System.Net.NetworkCredential]::new('', $password).Password
& ..\.venv\Scripts\python.exe -m alembic upgrade head
& ..\.venv\Scripts\python.exe -m app.seed_demo
Remove-Item Env:DEMO_MANAGER_PASSWORD
& ..\.venv\Scripts\python.exe -m pytest -q --postgres
& ..\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
~~~

The PostgreSQL tests create and remove their own schemas. Default Pytest runs use isolated SQLite databases. For a repeatable seed week, pass a Monday with `--week-start YYYY-MM-DD` to the seed command.

Open [Swagger UI](http://127.0.0.1:8000/docs). Sign in at `POST /api/workforce/auth/login` using restaurant slug `urban-kitchen`, email `manager.urban@example.com`, and the password you entered. Authorize with the returned bearer token.

| Workflow | Routes under `/api/workforce` |
| --- | --- |
| Access | `/auth/login`, `/auth/logout`, `/me` |
| Team and staffing | `/restaurant`, `/employees`, `/employees/{id}/approve`, `/employees/{id}/password`, `/employees/{id}/availability`, `/staffing` |
| Draft, publish and validate | `/schedules`, `/schedules/{id}`, `/schedules/{id}/validation`, `/schedules/{id}/publish` |
| Replacements, costs and proposals | `/schedules/{id}/assignments/{assignment_id}/replacements`, `/schedules/{id}/labor`, `/schedules/{id}/cost-preview`, `/schedules/{id}/proposals`, `/proposals/{id}/decision` |
| Employee requests | `/requests`, `/requests/leave`, `/requests/availability`, `/requests/swaps`, `/requests/{id}/consent`, `/requests/{id}/decision`, assignment `/swap-options` |
| Reporting | `/dashboard`, `/activity` |

The demo has 15 fictional employees, 35 assignments and a ₹45,000 weekly labor budget. Use the published schedule to test cheaper replacements, approve the seeded leave request to see affected assignments, or sign in as the named employee to request a swap. The original two MCP tools remain available. The full connector can additionally read planning inputs, validate schedules and save drafts or proposals. Its restaurant binding defaults to the seeded restaurant ID `1`.

## Phase 4 workspace

The root page is the password sign-in. Use restaurant slug `urban-kitchen` and the seeded manager email `manager.urban@example.com` with the password used at seed time. Employees use the same sign-in with their own credentials. To provision an account, open **Employees**, activate a draft if needed, and set a portal password in the employee detail panel. The backend selects the manager or employee view from the account role.

- **Overview and schedule** show real coverage and labor figures, a Recharts staffing trend, upcoming shifts, and a seven-day roster. Edit assignments on a draft and publish after validation. Use a replacement proposal for a published shift.
- **Employees and requests** support filtering, profile and availability updates, activation, manager decisions, and review of proposals from Claude or the workspace.
- **Labor, activity and settings** show weekly and daily costs, role breakdowns, replacement savings, recorded MCP tool results, restaurant policy, and staffing requirements.
- **Employee portal** shows published shifts and request status. Employees can request leave, report an absence, submit availability changes, or request and consent to a shift swap.

The manager workspace refreshes its roster, requests and MCP activity every 15 seconds while visible. Week-based timestamps and staffing figures use the restaurant timezone. The MCP endpoint and connector token are separate from workforce sign-in.

### Seed, build, and run from CMD

With the project virtual environment activated, start from the project root and reuse the existing database:

~~~cmd
cd backend
python -m app.seed_demo --prompt
cd ..\frontend
npm run build
cd ..\backend
python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
~~~

From another activated CMD at the project root, run `python backend\verify_local.py`. Open [the built workspace](http://127.0.0.1:8000/), sign in with your seeded manager account, and look for the test draft under **Employees**. The seeder preserves existing employees, login passwords and schedules.

## Phase 7 deployment

The release uses Supabase PostgreSQL, the Render API and MCP server, and the Vercel frontend. Follow the [deployment runbook](docs/DEPLOYMENT.md) to publish the current revision, configure the provider dashboards, and verify the actual hosted URLs. The [Claude setup](docs/CLAUDE_SETUP.md) covers the separate live onboarding test. Demo passwords and MCP tokens are managed in Render, and the frontend receives only the public backend origin.

## Phase 5 MCP workflows and Phase 6 verification

The connector exposes typed tools for scheduling, replacement, labor costs, swaps, onboarding, leave and availability. The manager workspace owns approvals and publication. Migration `0004_mcp_write_receipts` adds transactionally persisted retry receipts. Run `python -m alembic upgrade head` from `backend` before restarting a database migrated through Phase 4.

The existing suite passed 13 tests on SQLite after MCP registration, and the PostgreSQL MCP regression passed in a temporary schema. The current code passed a standalone TypeScript check. The complete final suite, production rebuild and browser smoke run remain unverified following automatic execution review. See the [tool reference](docs/MCP_TOOLS.md), [demo prompts](docs/DEMO_PROMPTS.md) and [measured QA results and commands](docs/TEST_REPORT.md).

## References

- [FastMCP ASGI mounting and lifespan](https://gofastmcp.com/docs/integrations/fastapi)
- [FastMCP HTTP transport and stateless sessions](https://gofastmcp.com/docs/deployment/http)
- [FastMCP token verification](https://gofastmcp.com/docs/servers/auth/token-verification)
- [MCP Streamable HTTP specification](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)
- [Claude remote custom connectors](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)
- [FastMCP client bearer authentication](https://gofastmcp.com/docs/clients/auth/bearer)
- [Render Blueprint reference](https://render.com/docs/blueprint-spec)
- [Render free-plan limits](https://render.com/docs/free)

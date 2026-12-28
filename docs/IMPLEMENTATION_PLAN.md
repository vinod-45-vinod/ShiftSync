# ShiftSync implementation checklist

## Phase 1

- [x] Inspect the workspace and read the Volopay assignment.
- [x] Document the product, architecture and six workflow acceptance criteria.
- [ ] Initialize Git metadata in the project root. The current sandbox denies writes to .git.

## Phase 2

- [x] Add shared employee service, PostgreSQL schema migration, REST handlers, MCP tools, manager directory and protocol tests.
- [x] Verify REST-only liveness, database readiness, manager authorization and persisted edits against SQLite.
- [x] Start the full FastAPI/FastMCP app and apply the Alembic migration to a local SQLite test database.
- [x] Run the live FastMCP client check for authenticated initialization, discovery, scope rejection, tool calls and persisted records.
- [x] Build the frontend and verify draft and edit persistence across MCP, REST and the browser.
- [x] Repeat the live checks against the planned PostgreSQL database.

### Local verification results

| Check | Observed result |
| --- | --- |
| REST and MCP Pytest | 2 passed with the installed FastMCP 3.2.0 backend and SQLite. The protocol test verified migration, authentication, discovery, draft creation, duplicates, REST edits and persistence across app restarts. |
| Loopback HTTP smoke | Full Uvicorn app started. Liveness and readiness passed. The real FastMCP client reached the loopback MCP endpoint and verified missing and invalid tokens, read-only scope, discovery and both tool calls. A new MCP client and the manager REST API retrieved the same stored draft. |
| Frontend | TypeScript and Vite build passed. Playwright in Chrome authenticated as manager, found the MCP-created draft, edited its job role, refreshed the directory and confirmed the saved role through REST. |
| PostgreSQL | The user terminal ran `python backend/verify_postgres.py` against PostgreSQL 16.16. Startup, migration, authentication, MCP discovery and both tool calls, frontend serving, and a manager REST edit all passed. A fresh PostgreSQL connection confirmed the saved draft edit. |

## Render and Claude verification

- [x] Prepare the Docker image definition and Render Blueprint with a private database, generated tokens and a readiness probe.
- [x] Verify startup migrations, one-time seeding and the Render hostname rules in a local simulation.
- [x] Sign in to Render, as confirmed by the user.
- [ ] Publish the source to a private repository and deploy the Blueprint to Render.
- [ ] Confirm that the Render service is live and verify unauthenticated rejection plus authenticated discovery at its public HTTPS MCP endpoint.
- [ ] Connect the Render MCP endpoint in Claude and use a prompt to create a draft.
- [ ] Confirm the Claude-created draft appears in the hosted directory and its edits persist.

The Blueprint YAML was parsed locally and the Linux frontend packages are present in the npm lockfile. This session could not build the container through Docker Desktop. No public service or actual Claude session has been verified.

## Phase 3

- [x] Implement manager approval, employee self-service sign-in, and portal token rotation and revocation.
- [x] Verify upgrade from an existing Phase 2 database, authorization and token lifecycle with Pytest on SQLite.
- [x] Verify approval, mobile employee sign-in and revoked-token rejection in Chrome.
- [x] Apply the onboarding migration on PostgreSQL as part of upgrading through migration 0003.

Three backend tests passed, and the TypeScript and Vite build passed. Alembic emitted the expected PostgreSQL migration SQL. The live onboarding browser check used SQLite.

## Workforce backend

- [x] Add migration 0003 for restaurant-scoped employees, accounts, sessions, availability, staffing, schedules, assignments, requests, proposals and activity.
- [x] Implement password sessions, manager and employee authorization, and scoped REST and MCP services.
- [x] Implement weekly draft editing, coverage and cost validation, versioned publication, replacements, budget previews, and transactional proposal decisions.
- [x] Implement leave, absence, availability changes, and colleague-consented shift swaps.
- [x] Implement dashboard statistics, activity and OpenAPI routes.
- [x] Seed The Urban Kitchen with a ₹45,000 budget, 15 fictional employees, 28 staffing requirements, 35 published assignments and three pending requests.
- [x] Run a local migrated and seeded SQLite backend through Uvicorn, OpenAPI and the FastMCP client.
- [x] Apply migration 0003 to the live PostgreSQL database from Windows CMD.
- [x] Run the expanded suite against local PostgreSQL. All 13 tests passed with one non-blocking warning.
- [x] Seed The Urban Kitchen in local PostgreSQL.
- [x] Start the PostgreSQL-backed app at `http://127.0.0.1:8000` and verify health and readiness.
- [x] Verify anonymous and invalid-token rejection, read-only creation denial, authenticated MCP initialization, and tool discovery.
- [x] Create `shiftsync-smoke-fbb4801fb93c@example.com` as a draft through `create_employee` and retrieve the same stored draft through `list_employees` and manager REST.
- [x] Connect workforce password login, dashboard, schedule validation and publishing, and request review to the existing workforce API. Preserve the token-based directory and portal.

The earlier Windows CMD run without `--postgres` passed 11 SQLite tests in 11.57 seconds. After the hosting and frontend changes, 13 tests passed on SQLite. The Vite build and Chrome checks passed for the original manager login, an authenticated MCP-created draft, a persisted edit, approval, and workforce password login, dashboard, labor and coverage review, request listing and sign-out. Repeated hosted startup seeded the isolated SQLite demo once, and the seeded week passed coverage at ₹38,610.

The latest user-run Windows CMD checks confirmed PostgreSQL at `0003_workforce` (head), 13 passing PostgreSQL tests, successful demo seeding, and a working authenticated MCP draft workflow backed by PostgreSQL.

## Phase 4 frontend

- [x] Build the responsive manager shell and separate password-authenticated employee workspace. Preserve both legacy token routes.
- [x] Connect dashboard, weekly scheduling, employees, requests, labor costs, MCP activity, and settings to tenant-scoped REST.
- [x] Add employee published shifts, leave and absence requests, availability changes, swap requests and colleague consent.
- [x] Use versioned schedule updates, real approval endpoints, loading and error states, post-mutation reloads and foreground polling.
- [x] Record authenticated MCP tool success and failure and display them in the activity log.
- [x] Build TypeScript and Vite, run 13 backend tests, and check the application in Chrome at 1440 px and 390 px.
- [ ] Verify the Phase 4 screens on the user's PostgreSQL instance and the deployed Render service.

Local verification used Uvicorn and a seeded, temporary SQLite database. Chrome exercised the dashboard and Recharts, live MCP draft activation, roster and availability edits, manual shift assignment, foreground refresh, publication of a validated week, a real labor comparison and manager proposal approval, recorded MCP outcomes, budget and staffing updates, and mobile swap, leave and availability submissions. The narrower manager view kept calendar scrolling inside the table. Existing PostgreSQL records were preserved.

## Phase 5 MCP workflows

- [x] Register typed read and draft tools for all six workflows using shared workforce services and restaurant-scoped credentials.
- [x] Add structured findings, version checks, manager review gates, transaction-backed retry receipts and activity logging.
- [x] Show MCP swap recommendations and backend labor breakdowns in the manager workspace.
- [x] Add MCP protocol tests and a real-browser verifier using isolated demo data.
- [x] Document [MCP contracts](MCP_TOOLS.md) and [demo prompts](DEMO_PROMPTS.md).
- [ ] Obtain final results for the new six-workflow tests on SQLite and PostgreSQL and the browser run.

## Phase 6 release QA

- [x] Review auth, tenant boundaries, secrets, application dependencies, CORS, SQL access and manager approval paths.
- [x] Run the original 13-test SQLite regression and the isolated PostgreSQL MCP smoke test after registering the new tools.
- [x] Run frontend TypeScript and record measured outcomes and limitations in [TEST_REPORT.md](TEST_REPORT.md).
- [ ] Confirm complete final test and production build results.
- [ ] Verify the actual Chrome workflow run and resolve any remaining failures.
- [ ] Commit the tested version from a writable Git repository and confirm exclusions against the index.
- [x] Obtain authorization to start Phase 7. The remaining Phase 6 checks stay open.

## Phase 7 deployment

- [x] Configure the Supabase-backed Render Blueprint and Vercel SPA deployment.
- [x] Add exact Vercel origin access, hosted database bootstrap for both demo roles and backend-only connector credentials.
- [x] Build with a test HTTPS API origin and pass the three hosted configuration tests, including demo role login, CORS and separate MCP origin checks.
- [x] Document [deployment](DEPLOYMENT.md) and [Claude setup](CLAUDE_SETUP.md).
- [ ] Push the deployment configuration to the existing GitHub repository.
- [ ] Configure dedicated Supabase, deploy Render and Vercel, and verify their public URLs and persistence.
- [ ] Run actual Claude onboarding and verify the draft and manager edits in the hosted workspace.

The local split deployment tests passed on SQLite. Automatic review blocked the full-suite rerun after flagging unexpected outbound telemetry, and Docker Desktop access was denied in this session. Public deployment and Claude checks remain open.

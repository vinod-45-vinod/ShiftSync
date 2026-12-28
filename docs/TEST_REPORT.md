# ShiftSync test report

Verification date in Bengaluru: 29 December 2026. Tests use fictional records. The PostgreSQL test option creates temporary schemas, and the browser verifier migrates and seeds a disposable SQLite database. No migration was applied to the user's existing PostgreSQL schema during this review.

## Observed results

| Check | Command or method | Observed result |
| --- | --- | --- |
| Existing backend suite after registering the Phase 5 tools | `python -m pytest -q` from `backend` | 13 passed, 0 failed, 1 Authlib deprecation warning, 22.22 seconds. This run preceded the last QA changes and new workflow tests. |
| PostgreSQL MCP proof-of-concept regression | `python -m pytest -q --postgres tests/test_mcp_http.py` | 1 passed, 0 failed, 1 Authlib warning, 14.21 seconds. The isolated schema migrated before protocol and REST checks. |
| Vite and TypeScript after adding the recommendation view | `npm run build` and `node_modules\.bin\tsc.cmd --noEmit` from `frontend` | Passed. The Vite build transformed 2,393 modules in 19.96 seconds. This run preceded switching the labor charts to the backend breakdown. |
| Migration inventory | `python -m alembic heads` | `0004_mcp_write_receipts (head)`. |
| Syntax and type checks after the labor view changes | `python -m compileall -q app migrations tests verify_browser.py` and `node_modules\.bin\tsc.cmd --noEmit` | Both passed. |
| Live browser harness | `python verify_browser.py` | Uvicorn was reached, and FastMCP rejected missing, invalid and read-only write credentials. The full Chrome result was unavailable. |
| New six-workflow tests and final reruns | `python -m pytest -q --tb=short`, `python -m pytest -q --postgres --tb=short`, and final frontend production build | Earlier workflow runs had failures while developing the tests. Final pass/fail totals are unverified. Automatic review blocked retrieval after detecting unexpected outbound Visual Studio telemetry, including an attempt with application sockets restricted to loopback. |
| Root Git repository | `git init -b main` | Permission denied on the root `.git`. A commit and history inspection require a writable Git checkout. |

The new workflow suite exercises MCP discovery and schemas, a draft and manager publish, candidate eligibility and labor impact, consent-gated swaps, employee drafts and staged availability, leave remediation, credential separation and cross-restaurant schedule access. The established suite covers role mismatches, overlap, approved leave, unavailability, weekly limits, staffing, stale revisions, auth expiry and request decisions.

## Security review

- Password sessions use salted PBKDF2-SHA256 and a 600,000 iteration setting. Session tokens have an eight-hour lifetime and are stored as digests. Manager, employee and connector routes use different authorization checks.
- REST resolves the restaurant and role from the authenticated session. The connector identity is pinned to the configured restaurant and scoped per tool. Queries use SQLAlchemy expressions with bound values. MCP exposes no general query or manager approval tool.
- Application requests are same-origin. The backend admits only configured hostnames and rejects untrusted MCP Origin values. Cross-origin frontend headers must be addressed for the proposed Vercel deployment.
- REST validation removes rejected input values from error responses. Tokens and passwords are configured in the environment. The workspace ignore rules exclude real env files, credential files, database files and logs. Without root Git metadata, tracked files and prior history could not be audited.
- The runtime contains no AI model or internal inference/API integration. The connector uses fixed bearer credentials from the environment. Claude documents this header configuration. Actual sign-in, tool invocation and persistence from Claude require the hosted test. [Claude custom connectors](https://support.claude.com/en/articles/11176164-use-connectors-to-extend-claude-s-capabilities)
- Before public demonstration, verify rate limits on password login, HTTPS and cross-origin policy for the deployment, and plan connector token rotation. Connector credentials are shared and have no automatic expiry. A database outage can prevent activity from being recorded.

## Run the remaining checks from Windows CMD

Run from the project root with the existing virtual environment activated. The PostgreSQL command uses temporary schemas on the database in the local environment. The Playwright verifier uses an isolated database and the built frontend.

```bat
cd frontend
npm run build
cd ..\backend
python -m pytest -q --tb=short
python -m pytest -q --postgres --tb=short
python -m pip install playwright
python -m playwright install chromium
python verify_browser.py
```

To run the application against the existing demo database, apply the additive migration and restart the existing Uvicorn process:

```bat
cd backend
python -m alembic upgrade head
python -m alembic current
python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

In a second CMD window, activate the environment and run `python backend\verify_local.py` from the root. This verifier creates one fictional employee draft so a manager can confirm it in the UI. Keep Phase 7 pending until the local release checks are green. No public service or live Claude connection was verified in this review.

## Phase 7 deployment preparation

| Check | Observed result |
| --- | --- |
| `python -m pytest -q --tb=short tests/test_hosted_config.py` | 3 passed, 1 Authlib warning, 14.09 seconds. The isolated database bootstrapped twice, both demo logins passed, and the configured frontend received CORS headers. The unapproved origin received no CORS access and the MCP origin guard rejected the frontend origin. |
| `npm run build -- --outDir ../.venv/phase7-dist` | TypeScript and Vite passed with an example HTTPS backend origin in `VITE_API_BASE_URL`. The build contained that configured origin. |
| Deployment files | Render YAML and Vercel JSON parsed locally. The Docker Desktop API denied access in this session. |
| Full backend rerun | Final result unavailable. Automatic review blocked retrieval after flagging unexpected outbound Visual Studio telemetry. |
| Git | Checkout tracks `origin/main`. Current workspace permissions denied creation of `.git/index.lock`. GitHub CLI credentials were rejected in this session. |
| Render dashboard | The signed-in project was accessible and listed an existing unrelated service. No ShiftSync service or public URL was verified there. |

# Phase 7 deployment

Source repository: [vinod-45-vinod/ShiftSync](https://github.com/vinod-45-vinod/ShiftSync).

The initial Render deployment used commit `c969791` and the free Docker web service. On 29 December 2026, the [Render-hosted workspace](https://shiftsync-jhrm.onrender.com/) opened to the sign-in page, and [readiness](https://shiftsync-jhrm.onrender.com/health/ready) returned `{"status":"ready"}` with Supabase configured. The MCP URL is `https://shiftsync-jhrm.onrender.com/mcp`. Authenticated MCP calls, Claude onboarding, and the separate Vercel deployment are pending verification.

## Upgrade an existing deployment

1. Back up the production PostgreSQL application schema before pushing or triggering a build. Use a private Supabase backup or run the commands below from an authorized terminal with PostgreSQL client tools. Use the project's **Session pooler** host and role from Supabase **Connect**. Store the archive outside Git and shared folders. The command prompts for the password without placing it on the command line.

   ```powershell
   $env:PGSSLMODE = "require"
   pg_dump --host YOUR_SESSION_POOLER_HOST --port 5432 --username postgres.YOUR_PROJECT_REF --password --dbname postgres --schema public --format custom --file PRIVATE_BACKUP_PATH
   pg_restore --list PRIVATE_BACKUP_PATH
   ```

2. Require a successful dump and confirm the archive contains the application schema and data, including `alembic_version`, `restaurants`, `users`, `employees` and `schedules`. Test a restore in a disposable PostgreSQL database when available. Keep the private backup through verification.
3. Push the verified revision to the existing repository and manually deploy the same Render service. Startup applies additive `0005_self_service`; the legacy demo restaurant and accounts are retained.
4. Verify readiness, the new landing page, two empty registrations, invitation redemption, and customer bearer authentication from a real Claude chat. Confirm the evaluator manager and employee logins before sharing them. The Docker service already serves the app and API from one hostname.

## 1. Update the existing GitHub repository

From Windows CMD at the repository root, review the changes and check the index before committing:

```bat
git status --short
git add .gitignore README.md backend docs frontend
git diff --cached --check
git diff --cached --name-only
git commit -m "Prepare ShiftSync for Supabase, Render and Vercel"
git push origin main
```

Only the environment examples belong in the repository. If the GitHub CLI credential is rejected, run `gh auth login -h github.com` and `gh auth setup-git`, then repeat the push.

## 2. Set up Supabase PostgreSQL

1. Create a **dedicated** Supabase project for the fictional demonstration. Singapore is preferred if available on the selected plan, matching the Render Blueprint region.
2. Disable **Data API** under Supabase project settings, or leave it disabled during creation. FastAPI handles all access to ShiftSync tables and sessions. Keep the database password in the password manager and Render environment.
3. From **Connect**, copy the **Session pooler** connection URI on port `5432`. Substitute the database password, URL-encoding it if required. Add `?sslmode=require`, or `&sslmode=require` if the URI already has a query string. The session pooler supports IPv4 and preserves the PostgreSQL session that holds the startup migration lock. Use the Supabase CA and `sslmode=verify-full` when configuring certificate verification.
4. Set **Enforce SSL** in Supabase for this dedicated project.

References: [Connect to Postgres](https://supabase.com/docs/guides/database/connecting-to-postgres), [SSL enforcement](https://supabase.com/docs/guides/platform/ssl-enforcement), [Disable Data API](https://supabase.com/changelog/27876-dashboard-weekly-updates-01-07-24-08-07-24).

## 3. Deploy Render

1. Open [Render](https://dashboard.render.com/), choose **New > Blueprint**, and connect the existing GitHub repo. Grant the Render GitHub app access to ShiftSync. Use the `main` branch and the root `render.yaml`.
2. Set `DATABASE_URL` to the Supabase Session pooler URI. The Blueprint generates separate demo passwords and connector tokens. Review the proposed **free** web service before applying. It uses Supabase for persistence and creates no Render database.
3. Wait for the migration and demo seed messages in the deployment logs, then for the service to become **Live**. The health check path is `/health/ready`. The Docker startup runs `python -m app.bootstrap_host`, which takes a PostgreSQL lock, applies Alembic migrations and seeds the demo once. On later starts it applies a changed `DEMO_MANAGER_PASSWORD` to the Urban Kitchen demo manager and revokes that manager's prior sessions. The existing demo records are retained. To provision an employee account on an already-seeded demo database, use the manager workspace to set the active employee's password.
4. Copy the actual HTTPS origin shown by Render. The MCP endpoint is that origin followed by `/mcp`.

Render's public web service serves HTTPS. ShiftSync uses stateless Streamable HTTP with JSON responses, so MCP requests use ordinary HTTPS POSTs without a persistent event stream or server session. Run the public protocol verifier to confirm that the actual deployment handles initialization and tool calls.

References: [Render web services](https://render.com/docs/web-services), [Render Blueprint reference](https://render.com/docs/blueprint-spec), [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports).

If using a Render Shell for an authorized manual run, the working directory is `/opt/shiftsync/backend`. Run `python -m alembic current` to check the revision and `python -m app.bootstrap_host` to apply migrations and perform one-time seeding. The container start already performs these operations, including on the free service.

## 4. Deploy Vercel and configure CORS

1. From [Vercel](https://vercel.com/dashboard), choose **Add New > Project**, import the same repository and select **frontend** as the Root Directory. Use Vite and Node 22. The committed `frontend/vercel.json` installs from the lockfile, builds into `dist`, and routes SPA deep links to the entry page.
2. In **Production** environment variables, set `VITE_API_BASE_URL` to the actual Render HTTPS origin. Give it no path. Vite embeds this public value at build time. Supabase passwords, service-role credentials and session or MCP credentials belong outside Vercel.
3. Deploy Vercel and copy its stable production HTTPS origin. In Render **Environment**, set `FRONTEND_ORIGINS` to a JSON array containing that exact Vercel origin, without a trailing slash. Save and restart or redeploy Render. API requests use browser bearer headers and require no cross-origin cookies. Preview URLs require their own explicit origin entries.
4. Confirm the MCP setup panel on Vercel shows the Render URL. Copying the link from that panel should yield the Render origin followed by `/mcp`.

Reference: [Vite on Vercel](https://vercel.com/docs/frameworks/frontend/vite).

## 5. Verify the live release

From the repository root in Windows CMD with the virtual environment active:

```bat
set /p SHIFTSYNC_API=Paste the Render HTTPS origin without a trailing slash: 
curl.exe --fail "%SHIFTSYNC_API%/health/live"
curl.exe --fail "%SHIFTSYNC_API%/health/ready"
python backend\verify_local.py --remote "%SHIFTSYNC_API%/mcp"
```

The verifier prompts for the scoped connector token without echoing it. It checks health, anonymous rejection, initialization, discovery and authenticated listing over HTTPS. It leaves the database unchanged.

In the Vercel workspace use restaurant slug `urban-kitchen`. Sign in separately as `manager.urban@example.com` using the Render `DEMO_MANAGER_PASSWORD` and as `nisha.das@example.com` using `DEMO_EMPLOYEE_PASSWORD`. Both identities are fictional and scoped to the demo restaurant. Keep the passwords private, and use a separate browser profile for each session.

- [ ] Public frontend and a deep link load.
- [ ] Render liveness and Supabase-backed readiness pass.
- [ ] Manager and employee sign in and land in their respective workspaces.
- [ ] Public MCP initializes, discovers tools and lists persisted records.
- [ ] Claude creates a draft visible in Vercel. An edit survives refresh and an app restart.
- [ ] A manager publishes a validated draft, and the employee sees their own relevant published shifts.

After the evaluation, disconnect the evaluator connector and rotate its Render token. Suspend the demo or retire its accounts when the access window ends. Leave backend and frontend deployment tests open until observed results are recorded.

# ShiftSync MCP tools

For customer workspaces, generate a workspace bearer key in **Settings → Connect Claude**. Each request resolves the restaurant from that credential. Workspace managers can replace or revoke keys, and keys expire after 90 days. The configured demo connector remains supported for existing demonstrations.

The stateless Streamable HTTP endpoint is `/mcp`. Send `Authorization: Bearer <MCP_CONNECTOR_TOKEN>` with each request. Each credential is bound to `MCP_RESTAURANT_ID`. The connector has `employees:read`, `employees:draft`, `workforce:read` and `workforce:draft`. The optional `MCP_READ_TOKEN` has `employees:read` and can call `list_employees`. Missing or invalid credentials receive HTTP 401. The server keeps manager credentials separate.

Claude's Web custom connector supports fixed credentials in **Request headers**. Use an `Authorization` header with value `Bearer <connector token>` and select **No sign in** for the fixed-credential configuration. Supply a verified public HTTPS endpoint when available. Actual connection in Claude is pending. [Claude custom connector instructions](https://support.claude.com/en/articles/11176164-use-connectors-to-extend-claude-s-capabilities)

## Read tools

| Tool | Arguments | Response |
| --- | --- | --- |
| `list_employees` | None | Employee IDs, profiles, roles and statuses. |
| `get_scheduling_context` | None | Restaurant policy, currency, timezone, employees, availability, approved absences and staffing rules. |
| `get_schedule` | `schedule_id` | Schedule version, status and assigned shifts. |
| `get_labor_costs` | `schedule_id` | Scheduled cost, budget, balance and breakdown by local day and role in currency minor units. |
| `list_requests` | Optional `kind`, `status`, `limit` | Defaults to pending. Shows colleague acceptance and affected published shifts for leave, absence and availability changes. Pass null status for all states. |
| `find_eligible_replacements` | `schedule_id`, `assignment_id` | Candidates with role, availability, wage, resulting weekly minutes, projected labor cost and savings. |
| `validate_schedule` | `schedule_id`, `draft`, or `schedule_id`, `version` and `draft` together | Rule issues, staffing coverage, hours and labor costs. |
| `validate_swap` | `request_id` | Consent-gated validation of both replacements with current schedule versions. |
| `list_schedules` | None | Stored schedules, IDs and current versions. |
| `preview_labor_cost` | `schedule_id`, `proposal` | Current and projected cost, savings and validation for the supplied changes. |

## Draft and proposal tools

| Tool | Arguments | Result |
| --- | --- | --- |
| `create_employee` | `name`, `email`, `role`; optional `hourly_wage_minor` and `max_weekly_hours` | Draft employee profile for review. |
| `set_employee_availability` | `employee_id`, `availability` | Saves a rule for a draft employee, or creates a pending request for an active employee. |
| `create_schedule_draft` | `draft`; optional `schedule_id` and `version` together | Saves a validated draft or revises an existing unpublished week. |
| `propose_shift_change` | `schedule_id`, `proposal` | Saves proposed assignments for manager approval. |
| `propose_swap_approval` | `request_id`; optional `note` | Recommends a colleague-accepted pending request to the manager. |

A draft has a local Monday `week_start` and assignments with `employee_id`, `required_role`, `starts_at` and `ends_at`. Use ISO 8601 timestamps with offsets. A proposal has the observed `version` and `changes` with `assignment_id` and replacement `employee_id`. An availability rule has either `weekday` (Monday is 0) or `specific_date`, and a list of `windows` with local `start_time` and `end_time`. An empty list marks the day unavailable. Discover complete input and output schemas via `tools/list`.

Writes accept an optional 8–128 character `idempotency_key`. An exact retry returns the original response. Reusing a key with different inputs returns `idempotency_conflict`. A receipt is written in the same transaction as the change and scoped by restaurant and tool. Each authenticated execution is logged, including retries. For a stale version, reload and revalidate before submitting with a fresh key.

Existing integrations can still call `get_planning_inputs`, `find_replacements`, `edit_schedule_draft` and `propose_assignment_changes`. The legacy draft editor permits incomplete coverage. Manager publishing always enforces coverage. There is one schedule per restaurant and week. To optimize an unpublished week, revise its draft. To optimize a published week, submit changes as a pending proposal. Cost previews evaluate the supplied changes.

## Errors and approvals

A rejected tool call uses MCP `isError: true` with a JSON object in the first content text item. It contains `code`, `explanation` and `issues`. Issues include a rule `code`, `detail`, and available `employee_id`, `shift_id` and `assignment_index`. Fleet-wide issues such as budget or coverage can have null IDs. Validation tools return a structured report with `valid: false` for failed rules. Other codes include `invalid_input`, `forbidden`, `not_found`, `conflict`, `stale_version` and `validation_failed`.

Manager decisions run through the REST workspace and revalidate against current records. Swap approval updates both assignments in one transaction. A prior cost estimate describes only the evaluated replacement choices.

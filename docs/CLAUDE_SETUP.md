# Connect ShiftSync to Claude

The current deployment endpoint is `https://shiftsync-jhrm.onrender.com/mcp`. The steps below use the upgraded workspace key feature. For the previous demo deployment, use only the demo connector key shared privately by the operator. See [deployment](DEPLOYMENT.md) for the observed hosting results.

1. As manager, open **Settings → Connect Claude**. Copy the public MCP URL and generate a workspace key. Copy it while visible; it is stored as a digest and cannot be retrieved later.
2. Open Claude **Connectors** settings. Add a custom **Web** connector named **ShiftSync**. Enter the copied URL, choose **API key** and **Authorization: Bearer**, and paste the raw key. If the UI offers fixed request headers instead, enter header `Authorization` with value `Bearer <workspace key>`. Replacing or revoking the key invalidates the old value. Keys expire after 90 days.
3. Add the connector and enable it in a new conversation. Start by asking Claude to list employee names and draft statuses through ShiftSync.
4. Ask Claude to create a fictional draft using the example below. Check that the Claude message includes an actual successful `create_employee` call and the resulting ID. If the demo was already run, use a new fictional email or deliberately reuse the same idempotency key and inputs.

> Use the ShiftSync connector to create a draft employee named River Demo with email river-demo-claude@example.com, role server, hourly_wage_minor 18000 and a 30-hour weekly limit. Use idempotency key river-claude-onboarding-01. Confirm the returned employee ID and status.

Open the hosted workspace as manager, navigate to **Employees**, and find the draft by email. Edit its name and refresh. Sign back in if prompted and ask Claude to list employees again. Verify the same ID has the updated name and check **MCP activity**. Activate the profile separately if part of the demonstration.

For a protocol check, run `python backend\verify_local.py --remote https://shiftsync-jhrm.onrender.com/mcp` and enter the key at its hidden prompt. Separately record the successful tool call in Claude itself. Share temporary evaluator credentials and the demo-scoped key privately. Managers retain approval and publishing.

Reference: [Claude custom connectors and bearer credentials](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp).

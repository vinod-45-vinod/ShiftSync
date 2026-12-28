# Connect ShiftSync to Claude

The verified public MCP URL is pending. After [deployment](DEPLOYMENT.md), use the Render service's HTTPS origin followed by `/mcp`. First run `python backend\verify_local.py --remote` with the actual endpoint as its argument. That verifies MCP over HTTPS. A separate Claude test verifies the custom connector.

1. Open Claude's **Connectors** settings. Choose **Add > Custom > Web** and name it **ShiftSync**.
2. Enter the verified Render HTTPS MCP URL. If Claude offers **API key** authentication, select **Authorization: Bearer** and enter the raw Render `MCP_CONNECTOR_TOKEN`. If the interface uses **Request headers**, select **No sign in** and add header `Authorization` with value `Bearer <connector token>`. Enter the secret in the connector settings only.
3. Add the connector and enable it in a new conversation. Start by asking Claude to list employee names and draft statuses through ShiftSync.
4. Ask Claude to create a fictional draft using the example below. Check that the Claude message includes an actual successful `create_employee` call and the resulting ID. If the demo was already run, use a new fictional email or deliberately reuse the same idempotency key and inputs.

> Use the ShiftSync connector to create a draft employee named River Demo with email river-demo-claude@example.com, role server, hourly_wage_minor 18000 and a 30-hour weekly limit. Use idempotency key river-claude-onboarding-01. Confirm the returned employee ID and status.

Open the Vercel workspace as demo manager, navigate to **Employees**, and find the draft by email. Edit its name and refresh. Ask Claude to list employees again and verify the same ID has the updated name. Check **MCP activity** for the tool result. Activate the profile only as a separate manager decision if part of the demonstration.

Record the frontend URL, backend URL, MCP URL and successful Claude tool call at verification time. For evaluator access, share only the scoped connector token and the necessary demo account credentials through a private channel. The read-only token can list employees. The write-scoped connector can create drafts and proposals, with approvals owned by the manager workspace.

Reference: [Claude custom connectors and bearer credentials](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp).

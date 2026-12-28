# ShiftSync product specification

ShiftSync helps restaurant managers with 10–50 staff plan coverage and respond to changes during service. Claude is an external operator interface. ShiftSync stores drafts, validates changes, and gives managers control over publication. Employees will use a responsive portal to view published shifts and submit requests.

The Volopay assignment requires a live business demo, a Claude action that creates a real record, manual editing in the app, and no AI inside the app. Submission needs a live app URL, MCP URL, and pitch video of up to five minutes.

## Workflow acceptance criteria

| Workflow | Acceptance criteria |
| --- | --- |
| Automatic weekly scheduling | Claude proposes assignments covering required headcount by role. Backend flags uncovered shifts, overlaps, leave, unavailable hours, hour limits and budget violations. Only a manager can publish a validated version. |
| Emergency replacements | A manager requests candidates for a vacant shift. Eligible candidates match the role and pass leave, availability, overlap, hours and budget checks. Manager approval applies the replacement atomically. |
| Labor budget optimization | Compare original and proposed wage costs in the restaurant currency. Show savings and coverage. Reject changes that invalidate assignments or exceed the budget before manager approval. |
| Shift swaps | Employees can request swaps involving their own published shifts. Require colleague consent and manager approval. Revalidate both assignments and apply both changes together or neither. |
| Employee onboarding | MCP creates a persisted, validated draft with unique normalized email. The manager can edit and approve it. Approval activates the profile and issues an individual token for the employee portal. Managers can replace or revoke access. |
| Leave and availability | Employees manage their own availability and submit leave. Managers can approve or reject. Approved leave blocks new assignments and surfaces existing affected shifts. |

## Phase 2 demo

A manager supplies a connector credential, asks Claude to create a draft, then opens the employee directory and edits it. Invalid input, a repeated email, and unauthorized writes cause no changes.

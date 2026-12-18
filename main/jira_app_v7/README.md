# Jira Executor agent v7

V7 is the write-capable executor called by the V6 orchestrator after a human
approves one exact proposal. It can update only a Jira issue description. It
does not review or generate advice.

V7 rejects direct requests without V6's approved proposal in session state.
Before calling MCP, it validates the proposal hash and confirms that the
requested MCP arguments exactly match the approved issue, old description,
replacement description, and approval ID. The Jira MCP server checks that the
current description still matches the approved old value and verifies the
saved description after the write.

Do not expose or run V7 as a standalone user-facing agent. Use V6 in ADK Web:
see [`../jira_app_v6/README.md`](../jira_app_v6/README.md). V7 connects to the
local Jira MCP endpoint at `http://127.0.0.1:8765/mcp` and requires the Jira
REST account to have edit permission for the configured project.

This local ADK/MCP example does not authenticate the human approver. Production
deployment must add authenticated user identity and authorization, protect
the MCP endpoint, and persist approval/audit records in a trusted service.

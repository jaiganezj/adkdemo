# Jira ADK agent

This agent lives under `main/` as `jira_app_base`. It connects over local
Streamable HTTP to the custom Jira REST MCP server in
[`../../jira_mcp_server/`](../../jira_mcp_server/). The agent does not read or
receive Jira credentials.

## Run

Start the custom MCP server first by following
[`../../jira_mcp_server/README.md`](../../jira_mcp_server/README.md). In a
second terminal, start ADK Web from the repository root:

```bash
source .venv/bin/activate
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
adk web main
```

Select `jira_app_base` in ADK Web. To launch only this agent, use
`adk web main/jira_app_base`.

Prompts such as `List open issues in project AD` or `Summarize AD-123` use the
locally running MCP server.

The agent is read-only. Jira REST authentication and project enforcement are
implemented in the server, not in this agent.

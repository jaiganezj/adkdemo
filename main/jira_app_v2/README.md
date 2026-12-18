# Jira ADK agent v2

This app behaves like [`jira_app_base`](../jira_app_base/), using the same
read-only Jira tools from the local REST MCP server. The agent instructions
are kept in [`context.md`](./context.md) and loaded by `agent.py` at startup.

## Run

Start the MCP server by following
[`../../jira_mcp_server/README.md`](../../jira_mcp_server/README.md). In a
second terminal, from the repository root, run:

```bash
source .venv/bin/activate
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
adk web main/jira_app_v2
```

Or launch `adk web main` and select `jira_app_v2` in the app selector.

Edit `context.md` to change the agent's role, guidance, or safety boundaries.
Restart ADK Web after changing the file so the agent reloads its instruction.

When asked to review a story, the agent checks the description, Given/When/Then
structure, INVEST criteria, and whether Story Points are between 1 and 13.
The MCP server discovers Jira's Story Points field by name when reading an
issue; if that field is unavailable, the agent reports the criterion as unable
to validate.

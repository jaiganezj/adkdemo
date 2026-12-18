# Jira ADK agent v3

This app uses the same local, read-only Jira MCP tools as
[`jira_app_v2`](../jira_app_v2/). It defines a Pydantic output schema, captures
each request and clears stale output in a `before_agent_callback`, then
validates the structured review and saves a self-contained interactive HTML
report as an ADK artifact in `after_agent_callback`.

For one issue, v3 calls `jira_get_issue`. For multiple issues, it makes one
`jira_get_issues` call for explicit keys or one `jira_search` call for a filter.
Both return full descriptions and Story Points for all matching issues, then
v3 validates each result without separate per-issue calls. The MCP server
returns up to 50 issues per search; the report notes when Jira matched more
issues than were returned.

The combined report uses expandable `<details>` sections for criterion
evidence and the six INVEST qualities. A single-story report is saved as
`<ISSUE-KEY>-story-review.html`; a multi-story report is saved as
`jira-story-review-batch.html`, with MIME type `text/html`. Reports are saved
to `main/jira_app_v3/reports/` as well as ADK's artifact service. ADK Web treats
HTML artifacts as download-only; open the workspace `.html` file in a browser
to render it.

## Run

Start the Jira MCP server by following
[`../../jira_mcp_server/README.md`](../../jira_mcp_server/README.md). In a
second terminal, from the repository root, run:

```bash
source .venv/bin/activate
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
adk web main/jira_app_v3
```

Ask the agent to review an issue such as `AD-20`. Download the generated HTML
artifact from the ADK Web artifacts area. To make it available, ADK Web must be
started with an artifact service, as it is in the standard local setup.

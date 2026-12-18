# Custom Jira REST MCP server

This is a standalone, local MCP server that calls the Jira Cloud REST API
directly. It is not `mcp-atlassian` and it runs as a separate process from the
ADK agents.

The Jira browser URL you provided contains `/jira/`; the REST API base URL is
the site origin, `https://jaiganezj.atlassian.net`. The configured project key
is `AD`.

## Authentication

Jira Cloud REST API token authentication uses the Atlassian account email and
an Atlassian API token. Create a token at
[Atlassian API tokens](https://id.atlassian.com/manage-profile/security/api-tokens).
Do not use the Gemini API key here, and never paste either token into chat.

Create the server's private environment file:

```bash
cp jira_mcp_server/.env.example jira_mcp_server/.env
```

Set `JIRA_ACCOUNT_EMAIL` and `JIRA_API_TOKEN` in `jira_mcp_server/.env`.
The `.env` file is git-ignored; the token is loaded only by this server process,
not by the ADK agent.

## Install

The server uses MCP SDK v1 in its own virtual environment. The ADK client has
its own MCP dependency version, so keep these environments separate.

From the repository root:

```bash
python3 -m venv jira_mcp_server/.venv
jira_mcp_server/.venv/bin/python -m pip install \
  -r jira_mcp_server/requirements.txt
```

Run the MCP server tests with:

```bash
jira_mcp_server/.venv/bin/python -m unittest discover \
  -s jira_mcp_server/tests -v
```

## Run the MCP server

Start the server in terminal 1:

```bash
jira_mcp_server/.venv/bin/python jira_mcp_server/server.py
```

It listens only on `127.0.0.1:8765` and serves Streamable HTTP at
`http://127.0.0.1:8765/mcp`.

## Run the ADK agent

With the MCP server still running, start the ADK agent in terminal 2:

```bash
source .venv/bin/activate
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
adk web main/jira_app_base
```

The agent connects to `http://127.0.0.1:8765/mcp`. Keep both processes on the
same machine.

## Available tools and safety boundaries

- `jira_search` adds `project = AD` to every query, caps results at 50, and
  includes issue descriptions and Story Points for batch story reviews.
  Supply a JQL condition only; the server adds ordering.
- `jira_get_issue` accepts issue keys only from project `AD`.
- `jira_get_issues` retrieves details for multiple project issues in one Jira
  search request. It returns descriptions, Story Points, and any requested
  keys not found.
- `jira_get_issue` includes the description and discovers Jira's Story Points
  field by name so the agent can validate estimates. If no matching field or
  estimate is available, `story_points` is `null`.
- `jira_update_issue` can update only the description of an issue in the
  configured project. It requires a proposal hash and approval ID matching the
  exact issue key, expected current description, and replacement description.
  The server compares the current Jira description before writing and verifies
  the saved description afterward.
- The V4 Observer and V5 Advisor do not expose this write tool. V7 exposes only
  `jira_update_issue` and validates the approved V6 session payload and exact
  tool arguments before making the MCP call.
- The approval ID/hash bind the request to a specific proposal; they are not a
  replacement for authenticated user identity or authorization. The local
  ADK/MCP development services are unauthenticated and must not be exposed to
  untrusted networks. Use a least-privilege Jira identity and enforce
  application-level user authorization before production deployment.
- The server binds to loopback only. Jira permissions still determine which
  project data the account can read or edit.

The project key is configurable with `JIRA_PROJECT_KEY`, but the agent's
instructions and issue key checks should be kept in sync if it changes.

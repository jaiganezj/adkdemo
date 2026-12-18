# Jira story orchestrator v6

V6 is the user-facing orchestrator. It routes reviews to the V4 Observer,
advice to V5 over A2A, and approved description updates to the V7 Executor.
For advice, V6 runs the Observer then V5, stages the exact proposed description,
and asks the user to approve or reject it. V7 can execute only a validated
approval. Users provide natural language and a displayed approval code, not JSON.

V6 itself has no Jira write tool. V5 stores its advisory HTML report only in
GCS and returns its `gs://` URI; it does not write a local HTML file.

## Install and configure

From the repository root:

```bash
source .venv/bin/activate
python -m pip install -r main/jira_app_v6/requirements.txt
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
```

The Observer needs the Jira MCP server and GCS access; follow
[`../jira_app_v4/README.md`](../jira_app_v4/README.md) for its setup and
permissions.

## Run the Jira MCP and V5 A2A services

Start the local Jira MCP server and the A2A API server from the repository
root:

```bash
adk api_server main --a2a --host 127.0.0.1 --port 8001
```

The API server serves V5 at
`http://127.0.0.1:8001/a2a/jira_app_v5` and V4 at
`http://127.0.0.1:8001/a2a/jira_app_v4` (Observer). V6 calls the Observer
directly and V5 over A2A. Both are separate nodes in the ADK Web flow graph.
V5's A2A context builder forwards the validated Observer result without
requiring JSON from the user or asking the model to reconstruct it. The Jira
MCP server exposes `jira_update_issue` only to V7; its other agent tool filters
remain read-only. Configure
`ADK_GCS_LOG_BUCKET` and Application Default Credentials with GCS object-write
permission as described in [`../jira_app_v5/README.md`](../jira_app_v5/README.md).
The Jira REST identity must also have project edit permission for the executor.
Restart the A2A server after changing V5 code; an already-running server
continues using previously loaded code. Keep these development services on
loopback; they are unauthenticated.

## Run V6 in ADK Web

In another terminal:

```bash
adk web main/jira_app_v6
```

Open the printed local URL and ask for a review or advice. Example requests:

- `Review Jira issue AD-1 against the story criteria.`
- `Review issue AD-1 and advise me how to improve it.`

For an advice request, V6 runs Observer → Advisor, then shows the exact
description diff and an approval ID without a separate preparation step. If
the advice proposes changes for multiple issues and the request did not name
one, V6 asks which issue to submit for approval. Reply in a new turn with
`APPROVE <ID>` (or `GO AHEAD <ID>`) to apply it, or `REJECT <ID>` (or `NO GO
<ID>`) to discard it. The approval is for one issue description and expires
after 20 minutes. V7 checks the approved payload again, and the MCP server
refuses to write if Jira's current description differs from the reviewed one.

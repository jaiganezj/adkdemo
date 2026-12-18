# Jira Observer agent v4

The Observer (V4) uses the same Jira review schema, batch tools, and interactive
HTML report as [`jira_app_v3`](../jira_app_v3/). It adds timestamped audit logs
and stores the HTML report in a GCS session folder. V6 uses the Observer before
asking V5 for advice.

## GCS configuration

The configured bucket is `adk_demo_1912`; override it with
`ADK_GCS_LOG_BUCKET` if needed. V4 uses Application Default Credentials and
does not use a service-account key file:

```bash
gcloud auth application-default login
gcloud config set project YOUR_PROJECT_ID
```

Grant the authenticated identity `roles/storage.objectUser` on the bucket. The
daily JSONL log is read and rewritten for each event because Cloud Storage
objects do not support append. A generation precondition protects concurrent
writes. If GCS logging or report upload fails, the callback raises and the
agent turn does not report success.

The log object path is:

```text
gs://adk_demo_1912/logs/<session_id>/<YYYY-MM-DD>.jsonl
```

It records a numeric Unix timestamp in microseconds (`timestamp` and
`timestamp_unix_microseconds`) plus a readable UTC timestamp
(`timestamp_utc`) for user queries, before/after agent callbacks, model
requests/responses/errors, MCP tool requests/responses/errors, and HTML report
metadata. Log payloads redact email addresses and credential-like
fields/strings. This is pattern-based redaction, not a guarantee that all
sensitive business content is removed.

The full HTML report is stored separately under:

```text
gs://adk_demo_1912/reports/<session_id>/<YYYY-MM-DDTHH-MM-SS-ffffffZ>-<report-name>.html
```

The report filename also includes fractional seconds to prevent two reports
created in the same second from overwriting one another.

Reports are also saved locally under
`main/jira_app_v4/reports/<session_id>/`. The report includes Jira descriptions
and review evidence; it is not redacted like the audit log. ADK Web downloads
HTML artifacts instead of rendering them inline, so open the local `.html`
file in a browser. The final V4 response includes the structured review JSON as a separate
response part. A workflow caller can also serialize the `StoryReviewBatch`
directly and send it as V5's A2A request content.

## Install and run

From the repository root:

```bash
source .venv/bin/activate
python -m pip install -r main/jira_app_v4/requirements.txt
```

Start the Jira MCP server in one terminal by following
[`../../jira_mcp_server/README.md`](../../jira_mcp_server/README.md). In another
terminal, expose V4 over A2A:

```bash
source .venv/bin/activate
adk api_server main --a2a --host 127.0.0.1 --port 8001
```

In a third terminal, you can still launch the V4 UI directly:

```bash
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
adk web main/jira_app_v4
```

The existing A2A endpoint path remains `/a2a/jira_app_v4` for compatibility;
the agent card and workflow display name it `jira_observer_v4`. The endpoint is
loopback-only for local development. Do not expose this unauthenticated
development server to an untrusted network.

# Google ADK Enterprise-Readiness Workshop

Small, incremental Python agents for a workshop on building with Google's Agent
Development Kit (ADK). Each step is a separate app that you can select in ADK
Web.

For a consistent walkthrough of every app—including inputs, processing,
outputs, expected behavior, and five end-to-end demo queries—see the
[ADK Agent Demo Guide](./main/README.md).

## Workshop steps

| App | Demonstrates |
| --- | --- |
| `step_01_hello` | A minimal agent and instructions |
| `step_02_tools` | A read-only function tool using mock data |
| `step_03_guarded_tools` | Input validation and explicit error results at the tool boundary |
| `main/jira_app_base/` | ADK client for the standalone custom Jira REST MCP server |
| `main/jira_app_v2/` | Jira ADK agent with context loaded from a Markdown file |
| `main/jira_app_v3/` | Pydantic story reviews with downloadable interactive HTML reports |
| `main/jira_app_v4/` | Read-only Jira Observer with timestamped, session-scoped GCS audit logs |
| `main/jira_app_v5/` | A2A advisory endpoint accepting Observer review JSON |
| `main/jira_app_v6/` | Orchestrator with explicit approval before executor handoff |
| `main/jira_app_v7/` | Executor that applies one approved Jira description change |
| `jira_mcp_server/` | Local, project-scoped MCP server using Jira REST API v3 |

These are teaching examples, not a production-ready service. The examples use
mock data and do not implement enterprise identity, authorization, persistence,
or monitoring. In particular, ADK Web is for local development; its endpoints
are unauthenticated. Do not expose it to an untrusted or public network.

## Local setup

Requirements: Python 3.10+, Homebrew on macOS, Google Cloud CLI, and a Google
Cloud project with the Vertex AI API enabled, billing configured, and access to
`gemini-3.5-flash-lite`.

```bash
brew install --cask google-cloud-sdk
python -m pip install "google-adk==2.17.0"
gcloud auth application-default login
gcloud config set project YOUR_PROJECT_ID
```

Use your project ID (not the display name) and configure ADK to use the global
Vertex AI endpoint:

```bash
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
```

Run ADK Web from the repository root and select an app:

```bash
adk web main
```

Or launch one app directly:

```bash
adk web main/step_01_hello
```

The Jira agents can be launched directly with `adk web main/jira_app_base`,
`adk web main/jira_app_v2`, `adk web main/jira_app_v3`, or
`adk web main/jira_app_v4`. V5 is an A2A endpoint for advisory results from V4;
see [`main/jira_app_v5/README.md`](./main/jira_app_v5/README.md) for setup and a
sample request. V6 is the user-facing orchestrator; V7 is invoked only by V6 after explicit
approval. See [`main/jira_app_v6/README.md`](./main/jira_app_v6/README.md) for
the setup and workflow.

Open the local URL printed by ADK Web (usually `http://127.0.0.1:8000`). ADK
uses the Application Default Credentials created by
`gcloud auth application-default login`; the signed-in user needs permission
to call Vertex AI. An API key is not ADC.

The examples default to `gemini-3.5-flash-lite`; change the `model` value in each
`agent.py` if your Vertex AI project uses a different available model.

## Optional API-key smoke test

The API key is only needed for the separate REST smoke test; it is not used by
ADK Web in the ADC setup above. Copy the example environment file, add the key,
and run the test script:

```bash
cp .env.example .env
# Edit .env and set GOOGLE_GENAI_API_KEY.
bash scripts/test_vertex_api.sh
```

`.env` is git-ignored. Never commit or share the key.

## PostgreSQL session storage

For persistent local ADK Web sessions in PostgreSQL, see
[`postgres/README.md`](./postgres/README.md). This stores ADK sessions and
events; it is separate from the long-term memory service.

## Verify the tool examples

The tool tests use only local mock data and do not call a model:

```bash
python -m unittest discover -s tests -v
```

## Enterprise-readiness discussion

Use these examples to introduce the code shape, then discuss the production
work they intentionally leave out:

1. Authenticate callers at the application/API boundary and enforce
   authorization using trusted identity claims, not user prompts.
2. Keep tools least-privileged; validate inputs and require approvals for
   consequential writes.
3. Choose durable session, state, and artifact services for the deployment.
4. Add evaluation datasets, regression checks, tracing, metrics, and
   privacy-safe logging.
5. Add retries/timeouts, quotas, secret management, network controls, and
   deployment-specific security before exposing an API.

ADK Web is the workshop UI only. It is not the authenticated enterprise UI or
service boundary.

## Optional Jira MCP app

The [`jira_mcp_server/`](./jira_mcp_server/) process calls Jira REST API v3
directly and exposes read-only tools over local Streamable HTTP. The ADK app in
[`main/jira_app_base/`](./main/jira_app_base/) connects to it. See each folder's
README for installation, credentials, and the two-terminal run instructions.
[`main/jira_app_v2/`](./main/jira_app_v2/) is a parallel version that loads the
agent context from a Markdown file.

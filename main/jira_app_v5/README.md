# Jira story advisor v5

V5 is an A2A endpoint that accepts structured Observer (V4) story-review JSON
and returns criterion-based advice. V5 does not call Jira or the Observer. V6
forwards the validated review to V5 over A2A.

V5 stores its HTML report in GCS only; it does not write report files to the
local filesystem. The default bucket is `adk_demo_1912`; set
`ADK_GCS_LOG_BUCKET` to override it. Authenticate with Application Default
Credentials and grant the runtime identity `roles/storage.objectUser` on the
bucket.

## Run the A2A endpoint

Install the shared ADK environment dependencies:

```bash
source .venv/bin/activate
python -m pip install -r main/jira_app_v4/requirements.txt
python -m pip install -r main/jira_app_v5/requirements.txt
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
```

Start the local Jira MCP server as described in
[`../../jira_mcp_server/README.md`](../../jira_mcp_server/README.md), then start
the ADK A2A server from the repository root:

```bash
adk api_server main --a2a --host 127.0.0.1 --port 8001
```

The V5 agent card is available at
`http://127.0.0.1:8001/a2a/jira_app_v5/.well-known/agent-card.json`; the JSON-RPC
endpoint is `http://127.0.0.1:8001/a2a/jira_app_v5`. V4 is also hosted by this
server, but V6 calls the V4 Observer directly in its workflow.

The development server is unauthenticated and bound to loopback. Do not expose
it to an untrusted network. If the host or port changes, update the URL in
`agent.json` and the A2A server command.

## V5 request content

Send the complete V4 `StoryReviewBatch` JSON as the text content of the A2A
message. For a local ADK Web test, use the JSON object itself as the prompt.
V5 validates that there is at least one review and returns structured advice
JSON. It uploads the HTML report to GCS and returns the `gs://` URI.

Example request content:

```json
{
  "reviews": [
    {
      "issue_id": "AD-1",
      "description": "As a customer, I want to reset my password by email so that I can regain access to my account.\n\nAcceptance criteria:\nGiven an active account with a registered email address\nWhen the customer requests a password reset\nThen the system sends a single-use reset link to the registered email address\n\nGiven a valid, unexpired reset link\nWhen the customer submits a new password that meets the password policy\nThen the system updates the password and invalidates the reset link.",
      "valid_description": {
        "status": "PASS",
        "evidence": "The description clearly states the user, goal, and expected outcome."
      },
      "gherkin_format": {
        "status": "PASS",
        "evidence": "Acceptance criteria use Given, When, and Then clauses."
      },
      "invest": {
        "independent": {
          "status": "PASS",
          "evidence": "The story can be developed independently."
        },
        "negotiable": {
          "status": "PASS",
          "evidence": "Implementation details remain open for discussion."
        },
        "valuable": {
          "status": "PASS",
          "evidence": "Password reset restores customer account access."
        },
        "estimable": {
          "status": "PASS",
          "evidence": "The scope and acceptance behavior are clear."
        },
        "small": {
          "status": "PASS",
          "evidence": "The story covers one password reset flow."
        },
        "testable": {
          "status": "PASS",
          "evidence": "The acceptance criteria describe observable outcomes."
        }
      },
      "story_points": {
        "status": "PASS",
        "evidence": "The Jira estimate is 5 story points, within the accepted range."
      }
    }
  ],
  "missing_issue_keys": [],
  "search_total": 1
}
```

V5 preserves V4 statuses in its advice output. Recommendations and any rewritten descriptions are drafts for human review;
V5 never updates Jira. V6 may stage a suggested description for an explicit
approval by the user before V7 executes it.
The HTML report is stored at
`gs://<bucket>/reports/<session_id>/<timestamp>-<report-name>.html`; the V5
response includes the exact GCS URI.

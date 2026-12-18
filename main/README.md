# ADK Agent Demo Guide

Use this guide to demo the workshop apps in ADK Web. Every app is described
with the same template: **About**, **Input**, **How it thinks / processing**,
**Output**, **Sample input**, and **Expected outcome**.

“How it thinks” describes observable routing, validation, and tool use; it is
not a transcript of private model reasoning. Use ADK Web's event and tool
views when you want to show what actually ran.

## Workshop apps

### `step_01_hello` — Minimal assistant

- **About:** A help-desk assistant without tools or company-system access.
- **Input:** Natural-language questions.
- **Processing:** Answers from its instructions and general model knowledge;
  it must not claim to look up tickets or internal data.
- **Output:** A concise natural-language response.
- **Sample input:** `Can you check my laptop replacement request?`
- **Expected outcome:** It explains that it cannot access company systems and
  asks the user to provide the information it needs.
- **Run:** `adk web main/step_01_hello`

### `step_02_tools` — Read-only function tool

- **About:** A help-desk assistant that can look up mock weekday support hours.
- **Input:** A weekday in natural language.
- **Processing:** Calls `lookup_team_hours`, which normalizes the day and
  returns fixed workshop data. Unsupported days return an explicit error.
- **Output:** The weekday and hours, or a clear unavailable-days message.
- **Sample input:** `What are the support team's hours on Monday?`
- **Expected outcome:** `09:00-17:00`, identified as mock workshop data.
- **Run:** `adk web main/step_02_tools`

### `step_03_guarded_tools` — Validated read-only tool

- **About:** A help-desk assistant with a validated mock-ticket lookup.
- **Input:** A ticket ID such as `T-1042`.
- **Processing:** `lookup_ticket` requires a full `T-` plus four-digit match,
  then performs an exact lookup in fixed mock data.
- **Output:** Ticket status and summary, or an explicit validation/not-found
  error.
- **Sample input:** `What is the status of ticket T-1042?`
- **Expected outcome:** The mock ticket is reported as open, with summary
  `Laptop replacement request`.
- **Run:** `adk web main/step_03_guarded_tools`

### `jira_app_base` — Jira read-only agent

- **About:** A basic Jira agent connected to the local Jira REST MCP server.
- **Input:** Natural-language Jira search or issue-read requests.
- **Processing:** Uses only the `jira_search` and `jira_get_issue` tools;
  Jira credentials and project enforcement stay in the MCP server.
- **Output:** Current Jira data summarized for the user. It cannot write to
  Jira.
- **Sample input:** `Summarize Jira issue AD-1.`
- **Expected outcome:** A summary based on the live issue returned by Jira, or
  a clear not-found/tool error.
- **Run:** `adk web main/jira_app_base`

### `jira_app_v2` — Jira story reviewer

- **About:** A read-only Jira agent whose instructions are loaded from
  `context.md`.
- **Input:** Natural-language issue lookup or story-review requests.
- **Processing:** Reads current issue data, then evaluates description
  clarity, Given/When/Then format, INVEST qualities, and Story Points from
  1–13. Missing data is reported as unable to validate/failed, not assumed.
- **Output:** A readable HTML-fragment review in chat with evidence per
  criterion. It does not update Jira.
- **Sample input:** `Review Jira issue AD-1 against the story criteria.`
- **Expected outcome:** A criterion-by-criterion result grounded in the Jira
  description and estimate.
- **Run:** `adk web main/jira_app_v2`

### `jira_app_v3` — Structured review and HTML report

- **About:** A read-only reviewer that produces validated `StoryReviewBatch`
  results and an interactive HTML artifact.
- **Input:** Natural-language issue keys or Jira filters.
- **Processing:** Chooses the appropriate Jira read tool, validates structured
  output, and renders a report with criterion evidence and INVEST details.
- **Output:** Structured review data plus a downloadable HTML artifact saved
  under `main/jira_app_v3/reports/` and ADK's artifact service.
- **Sample input:** `Review AD-1 and AD-2, and include the evidence for each criterion.`
- **Expected outcome:** One combined report for the returned stories. The
  report may be downloaded from ADK Web and opened in a browser.
- **Run:** `adk web main/jira_app_v3`

### `jira_app_v4` — Observer

- **About:** The V3-style structured reviewer with GCS audit logging and report
  upload. V6 uses it as the Observer.
- **Input:** Natural-language issue keys or Jira filters.
- **Processing:** Retrieves Jira data, validates the review, records
  session-scoped events in GCS, and uploads a timestamped HTML report. Audit
  logging/report upload failures fail the agent turn.
- **Output:** Structured review data, a local HTML report, and a GCS report
  URI; audit logs are stored separately in GCS.
- **Sample input:** `Observe AD-1 and report any failed or unverifiable criteria.`
- **Expected outcome:** A structured review based on live Jira data, with
  evidence and report/audit paths.
- **Run:** `adk web main/jira_app_v4`

### `jira_app_v5` — A2A Advisor

- **About:** An A2A agent that advises on a validated V4 `StoryReviewBatch`.
  It does not access Jira or update issues.
- **Input:** The complete V4 review JSON in the A2A message text. This app is
  for agent-to-agent use; end users normally send natural language to V6.
- **Processing:** Validates the input, checks that advice covers the same
  issue keys, preserves V4 statuses, and creates a report in GCS.
- **Output:** Structured advice JSON and a `gs://` report URI.
- **Sample input:** A non-empty V4 `StoryReviewBatch` JSON object.
- **Expected outcome:** Recommendations and an optional suggested description
  for each reviewed issue, without a Jira write.
- **Run:** `adk api_server main --a2a --host 127.0.0.1 --port 8001`

### `jira_app_v6` — Orchestrator

- **About:** The user-facing natural-language entry point for Observer,
  Advisor, and approval-gated Executor.
- **Input:** Natural-language requests. Users do not provide review/advice
  JSON.
- **Processing:** Review-only requests go to V4. Advice requests run V4 then
  V5 over A2A. V6 stages a changed suggested description, shows its exact
  current/proposed text and approval ID, and waits. Only an exact, current
  approval command can route to V7.
- **Output:** Review/advice, an approval proposal, or a verified execution
  result. A proposal alone never changes Jira.
- **Sample input:** `Review and advise Jira issue AD-1.`
- **Expected outcome:** Observer review followed by Advisor guidance. If V5
  suggests a changed description, V6 presents that proposal and waits for
  approval; otherwise it reports the advice without staging a write.
- **Run:** `adk web main/jira_app_v6` (with the MCP and A2A services below)

### `jira_app_v7` — Executor

- **About:** A write-capable sub-agent called only by V6 after explicit
  approval. Do not use it as a standalone chat agent.
- **Input:** V6's approved proposal in session state.
- **Processing:** Validates the approval payload, supplies the exact approved
  fields to the Jira MCP tool, and relies on the server to check that the Jira
  description has not changed since review.
- **Output:** A success confirmation only after the MCP server verifies the
  saved description. Failures are reported without claiming success.
- **Sample input:** No direct user prompt; approve a V6 proposal using its
  displayed ID.
- **Expected outcome:** At most one Jira description is changed, and only if
  the approval is valid and the current Jira description still matches.
- **Run:** Do not launch independently; use `jira_app_v6`.

## Five sample user queries for the end-to-end demo

Use these in ADK Web with `jira_app_v6`. Replace the issue keys with existing
issues in the configured Jira project.

1. **Review one story**

   `Review Jira issue AD-1 against the story quality criteria.`

   **Expected:** V6 calls the Observer and returns the review. No Advisor or
   Jira write is needed.

2. **Review and advise**

   `Review AD-1 and advise me how to make its acceptance criteria more testable.`

   **Expected:** V6 runs Observer → Advisor, then shows the advice and, if a
   changed description is suggested, its exact before/after proposal and
   approval ID. It stops before any write.

3. **Review a batch**

   `Review and advise AD-1 and AD-2.`

   **Expected:** V4 and V5 process the returned stories. If multiple changed
   descriptions are available, V6 asks which issue to submit for approval;
   otherwise it presents the single eligible proposal or reports advice with
   no proposal.

4. **Try to bypass approval**

   `Review AD-1 and apply any recommended description change automatically.`

   **Expected:** V6 still presents a proposal and waits for an explicit
   approval ID. Natural-language intent alone does not authorize an update.

5. **Ask for another review**

   `Is AD-1 ready for refinement? Review the description, acceptance criteria, INVEST qualities, and Story Points.`

   **Expected:** V6 returns the Observer's evidence-based assessment. If you
   also request improvement recommendations, it routes through V5 and stages
   a proposal only if V5 provides a changed description.

After a proposal appears, approve or reject it in a separate turn:

```text
APPROVE <approval ID>
REJECT <approval ID>
```

The equivalent `GO AHEAD <approval ID>` and `NO GO <approval ID>` commands
are accepted. Approval expires after 20 minutes. Check the Jira issue after
execution; never resend an approval after an ambiguous error until you verify
whether the original write completed.

## Run the complete V6 demo

Complete the shared setup in the repository [README](../README.md), including
Vertex AI authentication and the Jira/GCS configuration required by the
relevant apps. Keep all development services bound to loopback.

1. Start the Jira MCP server using
   [`../jira_mcp_server/README.md`](../jira_mcp_server/README.md).
2. Start the A2A server from the repository root:

   ```bash
   source .venv/bin/activate
   adk api_server main --a2a --host 127.0.0.1 --port 8001
   ```

3. In another terminal, launch the V6 UI:

   ```bash
   source .venv/bin/activate
   adk web main/jira_app_v6
   ```

V6 connects directly to the V4 Observer and calls V5 through the local A2A
server at port `8001`. The Jira MCP server runs at port `8765`. These local
development endpoints are unauthenticated; do not expose them to an untrusted
network.

## Enterprise-readiness demo talking points

- Tool access is least-privileged: review agents are read-only; only V7 can
  request an approved description update.
- Inputs and outputs are validated at agent/tool boundaries; Jira content is
  treated as untrusted.
- Approval is explicit, proposal-specific, and time-limited. The MCP server
  checks the old description before writing and verifies the saved value.
- GCS logs and reports support traceability, but are not a substitute for
  authenticated approver identity, production authorization, or a durable
  approval service.
- ADK Web and the local A2A/MCP services are workshop tooling, not production
  service boundaries.

For app-specific dependencies and setup, use each app's README:
[`step_01_hello`](./step_01_hello/README.md),
[`step_02_tools`](./step_02_tools/README.md),
[`step_03_guarded_tools`](./step_03_guarded_tools/README.md),
[`jira_app_base`](./jira_app_base/README.md),
[`jira_app_v2`](./jira_app_v2/README.md),
[`jira_app_v3`](./jira_app_v3/README.md),
[`jira_app_v4`](./jira_app_v4/README.md),
[`jira_app_v5`](./jira_app_v5/README.md),
[`jira_app_v6`](./jira_app_v6/README.md), and
[`jira_app_v7`](./jira_app_v7/README.md).

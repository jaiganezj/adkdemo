# Step 3: Validate tool inputs

Build on the previous step with a read-only mock ticket lookup. Validate the
ticket ID at the tool boundary and return explicit errors for malformed or
unknown IDs.

## Dependencies

- Python 3.10+
- `google-adk==2.17.0`
- Google Cloud CLI
- A Google Cloud project with Vertex AI API enabled, billing configured, and
  access to `gemini-3.5-flash-lite`

## Install and authenticate

Run these commands from the repository root. Homebrew is used to install the
Google Cloud CLI on macOS:

```bash
brew install --cask google-cloud-sdk
python3 -m venv .venv
source .venv/bin/activate
python -m pip install "google-adk==2.17.0"
gcloud auth application-default login
```

Set the project ID (not the display name) and model location in the same
terminal:

```bash
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
```

Your signed-in Google user needs permission to call Vertex AI. The API key used
by the optional curl smoke test is not used for this ADC setup.

## Run in ADK Web

From the repository root:

```bash
adk web main/step_03_guarded_tools
```

Open the local URL printed by ADK Web, usually `http://127.0.0.1:8000`.

## Try it

Ask:

- `What is the status of ticket T-1042?`
- `Look up ticket T-9999.`
- `Look up ticket T-1042 OR 1=1.`

The first request returns a mock ticket. The other requests return clear errors
instead of invented data or a result for a malformed ID.

## How it works

Open [`agent.py`](./agent.py). `lookup_ticket` trims whitespace, normalizes
the ID to uppercase, and requires a full match for `T-` followed by four
digits. It then performs an exact lookup in a fixed mock-data dictionary.
Validation and authorization for real enterprise tools must happen in trusted
application code, not in the agent prompt.

## Verify locally

From the repository root, run the focused tool tests:

```bash
python -m unittest discover -s tests -v
```

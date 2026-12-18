# Step 2: Read-only function tool

Add a simple read-only tool that looks up mock support-team hours. This step
shows how an agent can call a Python function to obtain data it was not given
in its instructions.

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
adk web main/step_02_tools
```

Open the local URL printed by ADK Web, usually `http://127.0.0.1:8000`.

## Try it

Ask:

- `What are the support team's hours on Monday?`
- `What are the support team's hours on Saturday?`

The first request should return mock hours. The second should explain that
hours are available for weekdays only. The tool does not read a real calendar
or company system.

## How it works

Open [`agent.py`](./agent.py). `lookup_team_hours` is registered in the agent's
`tools` list. ADK exposes the function name, type annotations, and docstring
to the model so it can decide when to call the tool. The Python function
normalizes the weekday and returns either mock data or an explicit error
result.

## Verify locally

From the repository root, run the focused tool tests:

```bash
python -m unittest discover -s tests -v
```

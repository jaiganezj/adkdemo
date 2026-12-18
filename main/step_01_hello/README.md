# Step 1: Minimal agent

Create a simple Gemini agent and try it in ADK Web. This step introduces the
agent definition without tools, external data, or session customization.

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
adk web main/step_01_hello
```

Open the local URL printed by ADK Web, usually `http://127.0.0.1:8000`.

## Try it

Ask:

- `What can you help me with?`
- `Can you check my laptop replacement request?`

The agent should describe its general help-desk role and clarify that it cannot
access company systems.

## How it works

Open [`agent.py`](./agent.py). `root_agent` is the entry point ADK Web discovers.
The `Agent` constructor sets:

- `name`: the agent identifier.
- `model`: the Gemini model to call.
- `description`: a short summary shown to agent users.
- `instruction`: the assistant's role and boundaries.

There are no tools in this step, so the agent cannot look up tickets or perform
actions.

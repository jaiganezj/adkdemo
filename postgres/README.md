# PostgreSQL session storage for ADK Web

This configures ADK Web's **session service** to persist conversation sessions
and events in your local PostgreSQL database on port `5432`. It does not
configure ADK's separate long-term memory service.

## Install the database driver

From the repository root, install the database extra and PostgreSQL async
driver into the same environment used to run ADK Web:

```bash
source .venv/bin/activate
python -m pip install -r postgres/requirements.txt
```

## Configure the connection

Copy the example and edit the URI with your PostgreSQL username, password, and
database name:

```bash
cp postgres/.env.example postgres/.env
```

The URI format is:

```text
postgresql+asyncpg://USER:PASSWORD@127.0.0.1:5432/DATABASE
```

URL-encode special characters in the username or password (for example, `@`
becomes `%40`). Keep `postgres/.env` private; it is git-ignored.

The PostgreSQL server must already be running, and the database/user must
exist with permission to create and modify tables. ADK manages its session
tables; it does not create the PostgreSQL database itself.

## Direct CLI equivalent

The equivalent of the SQLite command is:

```bash
adk web \
  --session_service_uri="postgresql+asyncpg://USER:PASSWORD@127.0.0.1:5432/DATABASE" \
  main
```

Replace the placeholders with your local PostgreSQL credentials and existing
database. The password appears in the process arguments; prefer the launcher
below, which reads the URI from the ignored env file.

## Launch ADK Web

Set the normal Gemini/Vertex AI ADC variables in the same terminal, then run:

```bash
export GOOGLE_GENAI_USE_ENTERPRISE=TRUE
export GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
export GOOGLE_CLOUD_LOCATION=global
unset GOOGLE_GENAI_USE_VERTEXAI GOOGLE_GENAI_API_KEY GOOGLE_API_KEY
scripts/run_adk_web_postgres.sh
```

The launcher reads the session URI from `postgres/.env` and starts ADK Web
with all apps under `main/`. The URI is not printed by the launcher.

## Verify persistence

Start a conversation in ADK Web, stop the server, and restart it with the same
launcher. The session should remain available. ADK creates its own session
tables in the configured database.

To confirm which session backend ADK selected, check the startup log for
`DatabaseSessionService` and the PostgreSQL URI scheme (credentials should be
redacted by ADK).

## Session storage vs. memory

PostgreSQL session storage persists chat sessions, events, and session state.
It does not automatically provide cross-session semantic memory or a vector
store. ADK's `--memory_service_uri` is a separate setting with separate
backends.

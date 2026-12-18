#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
env_file="${repo_root}/postgres/.env"
adk="${repo_root}/.venv/bin/adk"

if [[ ! -f "${env_file}" ]]; then
  printf 'Missing %s. Copy postgres/.env.example to postgres/.env and set the URI.\n' \
    "${env_file}" >&2
  exit 1
fi

if [[ ! -x "${adk}" ]]; then
  printf 'ADK executable not found at %s. Install the project dependencies first.\n' \
    "${adk}" >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "${env_file}"
set +a

: "${ADK_SESSION_SERVICE_URI:?Set ADK_SESSION_SERVICE_URI in postgres/.env}"
if [[ "${ADK_SESSION_SERVICE_URI}" != postgresql+asyncpg://* ]]; then
  printf 'ADK_SESSION_SERVICE_URI must use postgresql+asyncpg://.\n' >&2
  exit 1
fi

exec "${adk}" web --session_service_uri "${ADK_SESSION_SERVICE_URI}" main

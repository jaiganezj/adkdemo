#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd -- "${script_dir}/.." && pwd)"
env_file="${repo_root}/.env"

if [[ ! -f "${env_file}" ]]; then
  printf 'Missing %s. Copy .env.example to .env and set your values.\n' "${env_file}" >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "${env_file}"
set +a

: "${GOOGLE_GENAI_API_KEY:=${GOOGLE_API_KEY:-}}"
: "${GOOGLE_GENAI_API_KEY:?Set GOOGLE_GENAI_API_KEY in .env}"
: "${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT in .env}"
location="${GOOGLE_CLOUD_LOCATION:-global}"

printf 'header = "x-goog-api-key: %s"\n' "${GOOGLE_GENAI_API_KEY}" |
  curl --config - --fail-with-body --silent --show-error \
    -H 'Content-Type: application/json' \
    -d '{"contents":[{"role":"user","parts":[{"text":"Reply exactly: Vertex API works."}]}]}' \
    "https://aiplatform.googleapis.com/v1/projects/${GOOGLE_CLOUD_PROJECT}/locations/${location}/publishers/google/models/gemini-3.5-flash-lite:generateContent"

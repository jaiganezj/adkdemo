"""Redacted, session-scoped JSONL logging and HTML report uploads to GCS."""

import asyncio
import dataclasses
import json
import os
import re
from collections.abc import Mapping
from datetime import date, datetime, timezone
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any

from google.api_core.exceptions import NotFound, PreconditionFailed
from google.cloud import storage

GCS_BUCKET_NAME = os.environ.get("ADK_GCS_LOG_BUCKET", "adk_demo_1912").strip()

_EMAIL_PATTERN = re.compile(
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    flags=re.IGNORECASE,
)
_INLINE_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|secret|api[_-]?key|api[_-]?token|"
    r"access[_-]?token|refresh[_-]?token|authorization)\b"
    r"(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_BEARER_PATTERN = re.compile(
    r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"
)
_SENSITIVE_KEY_PARTS = (
    "email",
    "password",
    "passwd",
    "secret",
    "credential",
    "authorization",
)


@lru_cache(maxsize=1)
def _storage_client() -> storage.Client:
    if not GCS_BUCKET_NAME:
        raise RuntimeError("ADK_GCS_LOG_BUCKET must not be empty.")
    return storage.Client()


def safe_path_segment(value: str) -> str:
    """Reduce an identifier to a safe single path segment."""
    segment = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._-")
    if not segment:
        raise ValueError("A non-empty path segment is required.")
    return segment


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, type):
        return f"{value.__module__}.{value.__qualname__}"
    if isinstance(value, Enum):
        return _jsonable(value.value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        return "[BINARY_REDACTED]"
    if hasattr(value, "model_dump"):
        return _jsonable(value.model_dump(mode="python", exclude_none=True))
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _jsonable(dataclasses.asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(item) for item in value]
    return str(value)


def redact_payload(value: Any, key: str | None = None) -> Any:
    """Redact likely secret fields, email addresses, and inline credentials."""
    if key is not None:
        normalized_key = re.sub(r"[^a-z]", "", key.casefold())
        if (
            any(part in normalized_key for part in _SENSITIVE_KEY_PARTS)
            or normalized_key.endswith("token")
            or normalized_key in {"token", "apikey", "apitoken"}
        ):
            return "[REDACTED]"
        if normalized_key == "inlinedata":
            return "[BINARY_REDACTED]"

    if isinstance(value, Mapping):
        return {
            str(item_key): redact_payload(item, str(item_key))
            for item_key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    if isinstance(value, str):
        redacted = _EMAIL_PATTERN.sub("[REDACTED_EMAIL]", value)
        redacted = _BEARER_PATTERN.sub("Bearer [REDACTED]", redacted)
        return _INLINE_SECRET_PATTERN.sub(r"\1\2[REDACTED]", redacted)
    return value


def _append_daily_jsonl_sync(object_name: str, line: bytes) -> None:
    bucket = _storage_client().bucket(GCS_BUCKET_NAME)
    for _ in range(5):
        blob = bucket.blob(object_name)
        try:
            blob.reload()
            generation = blob.generation
            if generation is None:
                raise RuntimeError("GCS did not return an object generation.")
            current_data = blob.download_as_bytes(
                if_generation_match=generation
            )
        except NotFound:
            generation = 0
            current_data = b""
        except PreconditionFailed:
            continue

        try:
            blob.upload_from_string(
                current_data + line,
                content_type="application/x-ndjson",
                if_generation_match=generation,
            )
            return
        except PreconditionFailed:
            continue
    raise RuntimeError(
        f"Could not append audit event to GCS object {object_name} after retries."
    )


async def log_event(
    callback_context: Any,
    event_type: str,
    payload: Any,
) -> None:
    """Append one timestamped, redacted event to the session's daily log."""
    now = datetime.now(timezone.utc)
    elapsed = now - datetime(1970, 1, 1, tzinfo=timezone.utc)
    timestamp_unix_microseconds = (
        (elapsed.days * 86_400 + elapsed.seconds) * 1_000_000
        + elapsed.microseconds
    )
    session_id = safe_path_segment(callback_context.session.id)
    record = {
        "timestamp": timestamp_unix_microseconds,
        "timestamp_unix_microseconds": timestamp_unix_microseconds,
        "timestamp_utc": now.isoformat(timespec="microseconds").replace(
            "+00:00", "Z"
        ),
        "event_type": event_type,
        "session_id": session_id,
        "invocation_id": callback_context.invocation_id,
        "agent_name": callback_context.agent_name,
        "payload": redact_payload(_jsonable(payload)),
    }
    object_name = f"logs/{session_id}/{now:%Y-%m-%d}.jsonl"
    line = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )
    await asyncio.to_thread(_append_daily_jsonl_sync, object_name, line)


def report_object_name(
    session_id: str,
    filename: str,
    now: datetime | None = None,
) -> tuple[str, str]:
    """Build a unique, date-prefixed HTML report name and GCS object path."""
    timestamp = now or datetime.now(timezone.utc)
    session_segment = safe_path_segment(session_id)
    filename_segment = Path(filename).name
    dated_filename = f"{timestamp:%Y-%m-%dT%H-%M-%S-%fZ}-{filename_segment}"
    return f"reports/{session_segment}/{dated_filename}", dated_filename


def _upload_html_sync(object_name: str, content: str) -> None:
    blob = _storage_client().bucket(GCS_BUCKET_NAME).blob(object_name)
    blob.upload_from_string(
        content,
        content_type="text/html; charset=utf-8",
        if_generation_match=0,
    )


async def upload_html_report(
    session_id: str,
    filename: str,
    content: str,
) -> tuple[str, str]:
    """Store an HTML report under its session-specific GCS prefix."""
    object_name, dated_filename = report_object_name(session_id, filename)
    await asyncio.to_thread(_upload_html_sync, object_name, content)
    return object_name, dated_filename

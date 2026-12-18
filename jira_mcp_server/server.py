import hmac
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

try:
    from jira_mcp_server.approval import (
        approval_code,
        canonical_issue_key,
        description_change_sha256,
    )
except ModuleNotFoundError as exc:
    if exc.name != "jira_mcp_server":
        raise
    from approval import (
        approval_code,
        canonical_issue_key,
        description_change_sha256,
    )

load_dotenv(Path(__file__).with_name(".env"))

_REQUIRED_SETTINGS = ("JIRA_BASE_URL", "JIRA_ACCOUNT_EMAIL", "JIRA_API_TOKEN")
_missing_settings = [
    setting for setting in _REQUIRED_SETTINGS if not os.environ.get(setting)
]
if _missing_settings:
    raise RuntimeError(
        "Missing Jira REST settings: "
        + ", ".join(_missing_settings)
        + ". Copy jira_mcp_server/.env.example to jira_mcp_server/.env and fill it in."
    )

_parsed_base_url = urlsplit(os.environ["JIRA_BASE_URL"].rstrip("/"))
if (
    _parsed_base_url.scheme != "https"
    or not _parsed_base_url.netloc
    or _parsed_base_url.path
):
    raise ValueError("JIRA_BASE_URL must be an HTTPS origin without a path.")

_BASE_URL = f"{_parsed_base_url.scheme}://{_parsed_base_url.netloc}"
_ACCOUNT_EMAIL = os.environ["JIRA_ACCOUNT_EMAIL"]
_API_TOKEN = os.environ["JIRA_API_TOKEN"]
_PROJECT_KEY = os.environ.get("JIRA_PROJECT_KEY", "AD").strip().upper()
if re.fullmatch(r"[A-Z][A-Z0-9_]*", _PROJECT_KEY) is None:
    raise ValueError("JIRA_PROJECT_KEY must be a valid Jira project key.")

_MAX_RESULTS = 50
_TIMEOUT_SECONDS = 20.0

mcp = FastMCP(
    "local-jira-rest",
    instructions=(
        f"Jira REST API tools scoped to project {_PROJECT_KEY}. Search and "
        "retrieve issues, or update an approved issue description using the "
        "executor proposal fields."
    ),
    host="127.0.0.1",
    port=8765,
    streamable_http_path="/mcp",
    stateless_http=True,
)


def _issue_summary(issue: dict[str, object]) -> dict[str, object]:
    fields = issue.get("fields") or {}
    if not isinstance(fields, dict):
        fields = {}

    status = fields.get("status")
    assignee = fields.get("assignee")
    issue_type = fields.get("issuetype")
    priority = fields.get("priority")

    return {
        "key": issue.get("key"),
        "summary": fields.get("summary"),
        "status": status.get("name") if isinstance(status, dict) else None,
        "assignee": (
            assignee.get("displayName") if isinstance(assignee, dict) else None
        ),
        "issue_type": (
            issue_type.get("name") if isinstance(issue_type, dict) else None
        ),
        "priority": priority.get("name") if isinstance(priority, dict) else None,
        "updated": fields.get("updated"),
    }


def _issue_review_data(
    issue: dict[str, object],
    story_points_field_id: str | None,
) -> dict[str, object]:
    fields = issue.get("fields")
    if not isinstance(fields, dict):
        fields = {}
    return _issue_summary(issue) | {
        "description": _description_to_text(fields.get("description")).rstrip("\n"),
        "story_points": (
            fields.get(story_points_field_id)
            if story_points_field_id is not None
            else None
        ),
    }


def _review_fields(story_points_field_id: str | None) -> list[str]:
    fields = [
        "summary",
        "description",
        "status",
        "assignee",
        "issuetype",
        "priority",
        "updated",
    ]
    if story_points_field_id is not None:
        fields.append(story_points_field_id)
    return fields


def _canonical_issue_key(issue_key: str) -> str:
    return canonical_issue_key(issue_key, _PROJECT_KEY)


def _normalize_issue_keys(issue_keys: list[str]) -> list[str]:
    if not 1 <= len(issue_keys) <= _MAX_RESULTS:
        raise ValueError(f"issue_keys must contain between 1 and {_MAX_RESULTS} keys.")

    normalized_keys = []
    seen = set()
    for issue_key in issue_keys:
        normalized_key = _canonical_issue_key(issue_key)
        if normalized_key not in seen:
            normalized_keys.append(normalized_key)
            seen.add(normalized_key)
    return normalized_keys


async def _jira_get(path: str, params: dict[str, object]) -> dict[str, object]:
    async with httpx.AsyncClient(
        base_url=_BASE_URL,
        auth=(_ACCOUNT_EMAIL, _API_TOKEN),
        headers={"Accept": "application/json"},
        timeout=_TIMEOUT_SECONDS,
    ) as client:
        response = await client.get(path, params=params)
    if response.is_error:
        raise RuntimeError(
            f"Jira REST API returned HTTP {response.status_code}: "
            f"{response.text[:1000]}"
        )
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError("Jira REST API returned an unexpected response.")
    return payload


def _find_story_points_field_id(fields: list[object]) -> str | None:
    candidates = [
        (field["id"], field["name"].strip().casefold())
        for field in fields
        if isinstance(field, dict)
        and isinstance(field.get("id"), str)
        and isinstance(field.get("name"), str)
        and field["name"].strip().casefold()
        in {"story points", "story point estimate"}
    ]
    exact_matches = [field_id for field_id, name in candidates if name == "story points"]
    if len(exact_matches) == 1:
        return exact_matches[0]
    if len(exact_matches) > 1 or len(candidates) > 1:
        raise RuntimeError(
            "Jira has multiple Story Points fields; cannot identify the "
            "estimate field unambiguously."
        )
    return candidates[0][0] if candidates else None


async def _story_points_field_id() -> str | None:
    async with httpx.AsyncClient(
        base_url=_BASE_URL,
        auth=(_ACCOUNT_EMAIL, _API_TOKEN),
        headers={"Accept": "application/json"},
        timeout=_TIMEOUT_SECONDS,
    ) as client:
        response = await client.get("/rest/api/3/field")
    if response.is_error:
        raise RuntimeError(
            f"Jira REST API returned HTTP {response.status_code}: "
            f"{response.text[:1000]}"
        )

    fields = response.json()
    if not isinstance(fields, list):
        raise RuntimeError("Jira REST API returned an unexpected field list.")
    return _find_story_points_field_id(fields)


def _description_to_text(value: object) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return ""
    node_type = value.get("type")
    if node_type == "text":
        text = value.get("text")
        return text if isinstance(text, str) else ""
    if node_type == "hardBreak":
        return "\n"

    content = value.get("content")
    children = (
        "".join(_description_to_text(child) for child in content)
        if isinstance(content, list)
        else ""
    )
    if not children:
        attrs = value.get("attrs")
        if isinstance(attrs, dict) and isinstance(attrs.get("text"), str):
            return attrs["text"]
    if node_type in {
        "blockquote",
        "codeBlock",
        "heading",
        "listItem",
        "paragraph",
    } and children and not children.endswith("\n"):
        return f"{children}\n"
    return children


def _normalize_description(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n").rstrip()


def _plain_text_to_adf(description: str) -> dict[str, object]:
    lines = description.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {
                "type": "paragraph",
                "content": [{"type": "text", "text": line}] if line else [],
            }
            for line in lines
        ],
    }


def _validate_update_approval(
    issue_key: str,
    expected_description: str,
    new_description: str,
    approval_id: str,
    proposal_sha256: str,
) -> str:
    normalized_key = _canonical_issue_key(issue_key)
    expected_hash = description_change_sha256(
        normalized_key,
        expected_description,
        new_description,
    )
    if not hmac.compare_digest(proposal_sha256.lower(), expected_hash):
        raise ValueError("proposal_sha256 does not match the requested Jira change.")
    if not hmac.compare_digest(approval_id.upper(), approval_code(expected_hash)):
        raise ValueError("approval_id does not match the requested Jira change.")
    if not new_description.strip():
        raise ValueError("new_description must not be empty.")
    if len(new_description) > 32767:
        raise ValueError("new_description exceeds Jira's 32767-character limit.")
    return normalized_key


async def _update_jira_description(
    issue_key: str,
    expected_description: str,
    new_description: str,
    approval_id: str,
) -> dict[str, object]:
    path = f"/rest/api/3/issue/{issue_key}"
    async with httpx.AsyncClient(
        base_url=_BASE_URL,
        auth=(_ACCOUNT_EMAIL, _API_TOKEN),
        headers={"Accept": "application/json"},
        timeout=_TIMEOUT_SECONDS,
    ) as client:
        current_response = await client.get(path, params={"fields": "description"})
        if current_response.is_error:
            raise RuntimeError(
                f"Jira REST API returned HTTP {current_response.status_code}: "
                f"{current_response.text[:1000]}"
            )
        current_payload = current_response.json()
        fields = (
            current_payload.get("fields")
            if isinstance(current_payload, dict)
            else None
        )
        current_description = (
            _description_to_text(fields.get("description"))
            if isinstance(fields, dict)
            else ""
        )
        if _normalize_description(current_description) != _normalize_description(
            expected_description
        ):
            raise RuntimeError(
                "The Jira description changed after approval. Review the current "
                "story and request approval again."
            )

        update_response = await client.put(
            path,
            json={"fields": {"description": _plain_text_to_adf(new_description)}},
        )
        if update_response.is_error:
            raise RuntimeError(
                f"Jira REST API returned HTTP {update_response.status_code}: "
                f"{update_response.text[:1000]}"
            )

        verification_response = await client.get(
            path,
            params={"fields": "description"},
        )
        if verification_response.is_error:
            raise RuntimeError(
                "Jira accepted the update, but verification failed with HTTP "
                f"{verification_response.status_code}: "
                f"{verification_response.text[:1000]}"
            )
        verification_payload = verification_response.json()
        verification_fields = (
            verification_payload.get("fields")
            if isinstance(verification_payload, dict)
            else None
        )
        verified_description = (
            _description_to_text(verification_fields.get("description"))
            if isinstance(verification_fields, dict)
            else ""
        )
        if _normalize_description(verified_description) != _normalize_description(
            new_description
        ):
            raise RuntimeError(
                "Jira accepted the update, but the saved description did not "
                "match the approved proposal."
            )
    return {
        "issue_key": issue_key,
        "updated": True,
        "approval_id": approval_id,
        "description_sha256": description_change_sha256(
            issue_key,
            expected_description,
            new_description,
        ),
    }


@mcp.tool()
async def jira_search(jql_filter: str = "", limit: int = 20) -> dict[str, object]:
    """Search issues in the configured project using JQL conditions.

    Provide a JQL predicate only, without a project clause or ORDER BY.
    For example: status = "In Progress".
    """
    if not 1 <= limit <= _MAX_RESULTS:
        raise ValueError(f"limit must be between 1 and {_MAX_RESULTS}.")
    if re.search(r"\border\s+by\b", jql_filter, flags=re.IGNORECASE):
        raise ValueError("Provide JQL conditions only; ordering is added by the server.")

    conditions = [f"project = {_PROJECT_KEY}"]
    if jql_filter.strip():
        conditions.append(f"({jql_filter.strip()})")
    jql = " AND ".join(conditions) + " ORDER BY updated DESC"
    story_points_field_id = await _story_points_field_id()
    payload = await _jira_get(
        "/rest/api/3/search/jql",
        {
            "jql": jql,
            "maxResults": limit,
            "fields": ",".join(_review_fields(story_points_field_id)),
        },
    )

    issues = payload.get("issues", [])
    if not isinstance(issues, list):
        raise RuntimeError("Jira REST API returned an unexpected issues list.")
    return {
        "project": _PROJECT_KEY,
        "count": len(issues),
        "total": payload.get("total"),
        "issues": [
            _issue_review_data(issue, story_points_field_id)
            for issue in issues
            if isinstance(issue, dict)
        ],
    }


@mcp.tool()
async def jira_get_issues(issue_keys: list[str]) -> dict[str, object]:
    """Get full review data for multiple configured-project issues in one call."""
    normalized_keys = _normalize_issue_keys(issue_keys)
    story_points_field_id = await _story_points_field_id()
    jql = (
        f"project = {_PROJECT_KEY} AND "
        f"key in ({', '.join(normalized_keys)})"
    )
    payload = await _jira_get(
        "/rest/api/3/search/jql",
        {
            "jql": jql,
            "maxResults": len(normalized_keys),
            "fields": ",".join(_review_fields(story_points_field_id)),
        },
    )
    issues = payload.get("issues", [])
    if not isinstance(issues, list):
        raise RuntimeError("Jira REST API returned an unexpected issues list.")

    issue_data = [
        _issue_review_data(issue, story_points_field_id)
        for issue in issues
        if isinstance(issue, dict)
    ]
    issue_data.sort(
        key=lambda issue: (
            normalized_keys.index(issue["key"])
            if issue.get("key") in normalized_keys
            else len(normalized_keys)
        )
    )
    found_keys = {issue.get("key") for issue in issue_data}
    return {
        "project": _PROJECT_KEY,
        "requested_keys": normalized_keys,
        "count": len(issue_data),
        "total": payload.get("total"),
        "missing_issue_keys": [
            issue_key for issue_key in normalized_keys if issue_key not in found_keys
        ],
        "issues": issue_data,
    }


@mcp.tool()
async def jira_get_issue(issue_key: str) -> dict[str, object]:
    """Get details for an issue in the configured project, such as AD-123."""
    normalized_key = _canonical_issue_key(issue_key)

    story_points_field_id = await _story_points_field_id()
    fields = _review_fields(story_points_field_id)
    fields.append("created")
    payload = await _jira_get(
        f"/rest/api/3/issue/{normalized_key}",
        {"fields": ",".join(fields)},
    )
    return _issue_review_data(payload, story_points_field_id) | {
        "created": (payload.get("fields") or {}).get("created"),
    }


@mcp.tool()
async def jira_update_issue(
    issue_key: str,
    expected_description: str,
    new_description: str,
    approval_id: str,
    proposal_sha256: str,
) -> dict[str, object]:
    """Update only a Jira description matching a validated approved proposal."""
    normalized_key = _validate_update_approval(
        issue_key,
        expected_description,
        new_description,
        approval_id,
        proposal_sha256,
    )
    return await _update_jira_description(
        normalized_key,
        expected_description,
        new_description,
        approval_id,
    )


if __name__ == "__main__":
    mcp.run(transport="streamable-http")

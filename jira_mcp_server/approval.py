import hashlib
import json
import re


def canonical_issue_key(issue_key: str, project_key: str) -> str:
    normalized_key = issue_key.strip().upper()
    pattern = rf"{re.escape(project_key.strip().upper())}-([0-9]+)"
    match = re.fullmatch(pattern, normalized_key)
    if match is None:
        raise ValueError(
            f"issue_key must be an issue key in project {project_key.strip().upper()}."
        )
    return f"{project_key.strip().upper()}-{int(match.group(1))}"


def description_change_sha256(
    issue_key: str,
    expected_description: str,
    new_description: str,
) -> str:
    payload = json.dumps(
        {
            "issue_key": issue_key,
            "expected_description": expected_description,
            "new_description": new_description,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def approval_code(payload_sha256: str) -> str:
    return payload_sha256[:12].upper()

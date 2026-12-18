import hashlib
import json
import re
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field, model_validator

PENDING_PROPOSAL_STATE_KEY = "jira_executor_v7_pending_proposal"
APPROVED_PROPOSAL_STATE_KEY = "jira_executor_v7_approved_proposal"
FLOW_ACTION_STATE_KEY = "jira_orchestrator_v6_flow_action"
EXECUTION_RESULT_STATE_KEY = "jira_executor_v7_execution_result"
APPROVAL_TTL = timedelta(minutes=20)


def canonical_issue_key(issue_key: str, project_key: str) -> str:
    normalized_key = issue_key.strip().upper()
    normalized_project = project_key.strip().upper()
    match = re.fullmatch(
        rf"{re.escape(normalized_project)}-([0-9]+)",
        normalized_key,
    )
    if match is None:
        raise ValueError(
            f"issue_key must be an issue key in project {normalized_project}."
        )
    return f"{normalized_project}-{int(match.group(1))}"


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


class JiraDescriptionProposal(BaseModel):
    issue_key: str = Field(pattern=r"^[A-Z][A-Z0-9_]*-[0-9]+$")
    expected_description: str
    new_description: str = Field(min_length=1)
    approval_id: str = Field(pattern=r"^[A-F0-9]{12}$")
    proposal_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    proposed_at: datetime
    approved_at: datetime | None = None

    @model_validator(mode="after")
    def validate_proposal_hash(self) -> "JiraDescriptionProposal":
        expected_hash = description_change_sha256(
            self.issue_key,
            self.expected_description,
            self.new_description,
        )
        if self.proposal_sha256 != expected_hash:
            raise ValueError("The proposal hash does not match its change.")
        if self.approval_id != approval_code(expected_hash):
            raise ValueError("The approval ID does not match its change.")
        if self.proposed_at.tzinfo is None:
            raise ValueError("proposed_at must include a timezone.")
        if self.approved_at is not None and self.approved_at.tzinfo is None:
            raise ValueError("approved_at must include a timezone.")
        return self

    def ensure_current(self, now: datetime | None = None) -> None:
        current_time = now or datetime.now(timezone.utc)
        if current_time - self.proposed_at > APPROVAL_TTL:
            raise ValueError("The approval proposal has expired.")

    def ensure_approved(self, now: datetime | None = None) -> None:
        if self.approved_at is None:
            raise ValueError("The proposal has not been approved.")
        self.ensure_current(now)
        current_time = now or datetime.now(timezone.utc)
        if self.approved_at > current_time:
            raise ValueError("The approval timestamp is in the future.")


def create_proposal(
    issue_key: str,
    expected_description: str,
    new_description: str,
    project_key: str,
    now: datetime | None = None,
) -> JiraDescriptionProposal:
    normalized_key = canonical_issue_key(issue_key, project_key)
    payload_sha256 = description_change_sha256(
        normalized_key,
        expected_description,
        new_description,
    )
    return JiraDescriptionProposal(
        issue_key=normalized_key,
        expected_description=expected_description,
        new_description=new_description,
        approval_id=approval_code(payload_sha256),
        proposal_sha256=payload_sha256,
        proposed_at=now or datetime.now(timezone.utc),
    )

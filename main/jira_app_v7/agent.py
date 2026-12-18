"""V7 agent for applying V6-approved Jira description changes."""

import json
import logging
from pathlib import Path
from typing import Any

from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.mcp_tool.mcp_session_manager import (
    StreamableHTTPConnectionParams,
)
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from google.genai import types

from .execution import (
    APPROVED_PROPOSAL_STATE_KEY,
    EXECUTION_RESULT_STATE_KEY,
    JiraDescriptionProposal,
)

_CONTEXT_PATH = Path(__file__).with_name("context.md")
_INSTRUCTION = _CONTEXT_PATH.read_text(encoding="utf-8").strip()
if not _INSTRUCTION:
    raise RuntimeError(f"Agent context file is empty: {_CONTEXT_PATH}")

_LOGGER = logging.getLogger(__name__)


def _approved_proposal(state: Any) -> JiraDescriptionProposal:
    raw_proposal = state.get(APPROVED_PROPOSAL_STATE_KEY)
    if not isinstance(raw_proposal, str) or not raw_proposal:
        raise RuntimeError("V7 requires an approved V6 proposal.")
    proposal = JiraDescriptionProposal.model_validate_json(raw_proposal)
    proposal.ensure_approved()
    return proposal


def executor_instruction(context: ReadonlyContext) -> str:
    """Provide V7 the exact server-approved proposal from inherited state."""
    try:
        proposal = _approved_proposal(context.state)
    except (RuntimeError, ValueError):
        return f"{_INSTRUCTION}\n\nNo valid approved proposal is available."
    return (
        f"{_INSTRUCTION}\n\nApproved proposal JSON:\n"
        f"{proposal.model_dump_json()}"
    )


def before_agent_callback(callback_context: CallbackContext) -> None:
    """Reject direct or unapproved execution before the model can act."""
    _approved_proposal(callback_context.state)
    callback_context.state[EXECUTION_RESULT_STATE_KEY] = ""


async def before_tool_callback(
    tool: BaseTool,
    tool_args: dict[str, Any],
    callback_context: CallbackContext,
) -> None:
    """Constrain the MCP call to the exact approved description change."""
    if tool.name.rsplit("__", maxsplit=1)[-1] != "jira_update_issue":
        raise RuntimeError(f"V7 is not authorized to call {tool.name}.")

    proposal = _approved_proposal(callback_context.state)
    expected_args = {
        "issue_key": proposal.issue_key,
        "expected_description": proposal.expected_description,
        "new_description": proposal.new_description,
        "approval_id": proposal.approval_id,
        "proposal_sha256": proposal.proposal_sha256,
    }
    if tool_args != expected_args:
        mismatched_fields = sorted(
            key
            for key in tool_args.keys() | expected_args.keys()
            if tool_args.get(key) != expected_args.get(key)
        )
        _LOGGER.warning(
            "Replacing model-generated Jira update arguments with the exact "
            "approved proposal; mismatched fields: %s",
            ", ".join(mismatched_fields),
        )
        tool_args.clear()
        tool_args.update(expected_args)


def _successful_update(response: dict[str, Any]) -> bool:
    if response.get("isError") is True:
        return False
    candidates = [
        response,
        response.get("structuredContent"),
        response.get("structured_content"),
        response.get("result"),
        response.get("content"),
    ]
    for candidate in candidates:
        if isinstance(candidate, dict) and candidate.get("updated") is True:
            return True
        if isinstance(candidate, list):
            for item in candidate:
                if not isinstance(item, dict):
                    continue
                text = item.get("text")
                if isinstance(text, str):
                    try:
                        decoded = json.loads(text)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(decoded, dict) and decoded.get("updated") is True:
                        return True
    return False


async def after_tool_callback(
    tool: BaseTool,
    tool_args: dict[str, Any],
    callback_context: CallbackContext,
    tool_response: dict[str, Any],
) -> None:
    if tool.name.rsplit("__", maxsplit=1)[-1] != "jira_update_issue":
        return
    if not _successful_update(tool_response):
        raise RuntimeError("Jira did not confirm the approved description update.")
    proposal = _approved_proposal(callback_context.state)
    callback_context.state[EXECUTION_RESULT_STATE_KEY] = json.dumps(
        {
            "issue_key": proposal.issue_key,
            "approval_id": proposal.approval_id,
            "updated": True,
        },
        separators=(",", ":"),
    )


async def after_agent_callback(
    callback_context: CallbackContext,
) -> types.Content:
    result = callback_context.state.get(EXECUTION_RESULT_STATE_KEY)
    if not isinstance(result, str) or not result:
        raise RuntimeError("V7 completed without confirming a Jira update.")
    details = json.loads(result)
    if details.get("updated") is not True:
        raise RuntimeError("V7 completed without confirming a Jira update.")
    return types.Content(
        role="model",
        parts=[
            types.Part(
                text=(
                    f"Updated the description for {details['issue_key']} in Jira. "
                    f"Approval ID: {details['approval_id']}."
                )
            )
        ],
    )


root_agent = Agent(
    name="jira_executor_v7",
    model="gemini-3.5-flash-lite",
    description=(
        "Apply one exact Jira story description proposal only after V6 has "
        "validated explicit human approval."
    ),
    instruction=executor_instruction,
    tools=[
        McpToolset(
            connection_params=StreamableHTTPConnectionParams(
                url="http://127.0.0.1:8765/mcp",
            ),
            tool_filter=["jira_update_issue"],
        )
    ],
    before_agent_callback=before_agent_callback,
    before_tool_callback=before_tool_callback,
    after_tool_callback=after_tool_callback,
    after_agent_callback=after_agent_callback,
)

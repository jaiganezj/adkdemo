"""ADK orchestrator for V4 Jira reviews and V5 A2A advice."""

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from a2a.types import Part as A2APart
from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
from google.adk.a2a.converters.part_converter import (
    GenAIPartToA2APartConverter,
)
from google.adk.tools.agent_tool import AgentTool
from google.adk.tools.base_tool import BaseTool
from google.genai import types
from pydantic import ValidationError

try:
    from jira_app_v3.report import StoryReviewBatch
except ModuleNotFoundError as exc:
    if exc.name != "jira_app_v3":
        raise
    from main.jira_app_v3.report import StoryReviewBatch

try:
    from jira_app_v5.advice import StoryAdviceBatch
except ModuleNotFoundError as exc:
    if exc.name != "jira_app_v5":
        raise
    from main.jira_app_v5.advice import StoryAdviceBatch

try:
    from jira_app_v4.agent import (
        after_agent_callback as v4_after_agent_callback,
    )
    from jira_app_v4.agent import root_agent as v4_root_agent
except ModuleNotFoundError as exc:
    if exc.name != "jira_app_v4":
        raise
    from main.jira_app_v4.agent import (
        after_agent_callback as v4_after_agent_callback,
    )
    from main.jira_app_v4.agent import root_agent as v4_root_agent

try:
    from jira_app_v7.agent import root_agent as v7_root_agent
    from jira_app_v7.execution import (
        APPROVED_PROPOSAL_STATE_KEY,
        FLOW_ACTION_STATE_KEY,
        PENDING_PROPOSAL_STATE_KEY,
        JiraDescriptionProposal,
        create_proposal,
    )
except ModuleNotFoundError as exc:
    if exc.name != "jira_app_v7":
        raise
    from main.jira_app_v7.agent import root_agent as v7_root_agent
    from main.jira_app_v7.execution import (
        APPROVED_PROPOSAL_STATE_KEY,
        FLOW_ACTION_STATE_KEY,
        PENDING_PROPOSAL_STATE_KEY,
        JiraDescriptionProposal,
        create_proposal,
    )

_CONTEXT_PATH = Path(__file__).with_name("context.md")
_INSTRUCTION = _CONTEXT_PATH.read_text(encoding="utf-8").strip()
if not _INSTRUCTION:
    raise RuntimeError(f"Agent context file is empty: {_CONTEXT_PATH}")

V5_AGENT_CARD_URL = (
    "http://127.0.0.1:8001/a2a/jira_app_v5/.well-known/agent-card.json"
)
V6_REVIEW_BATCH_KEY = "jira_orchestrator_v6_review_batch"
V6_V4_REPORT_KEY = "jira_orchestrator_v6_v4_report"
V6_ADVICE_BATCH_KEY = "jira_orchestrator_v6_advice_batch"
V6_CANDIDATE_ISSUES_KEY = "jira_orchestrator_v6_candidate_issues"
V6_USER_REQUEST_KEY = "jira_orchestrator_v6_user_request"
V6_EXECUTION_RESULT_KEY = "jira_orchestrator_v6_execution_result"
_LOGGER = logging.getLogger(__name__)
_APPROVAL_COMMAND = re.compile(
    r"^\s*(?:APPROVE|GO\s+AHEAD)\s+([A-F0-9]{12})\s*$",
    flags=re.IGNORECASE,
)
_REJECTION_COMMAND = re.compile(
    r"^\s*(?:REJECT|NO\s+GO)\s+([A-F0-9]{12})\s*$",
    flags=re.IGNORECASE,
)
_AFFIRMATIVE_WITHOUT_CODE = re.compile(
    r"^\s*(?:YES|Y|OK|OKAY|SURE|APPROVE|GO\s+AHEAD|DO\s+IT|PLEASE\s+DO)\s*[.!]?\s*$",
    flags=re.IGNORECASE,
)
_CANCEL_SELECTION = re.compile(
    r"^\s*(?:CANCEL|STOP|NO|N|NO\s+THANKS|NOT\s+NOW)\s*[.!]?\s*$",
    flags=re.IGNORECASE,
)


def _user_text(callback_context: CallbackContext) -> str:
    user_content = callback_context.user_content
    return "\n".join(
        part.text
        for part in (user_content.parts if user_content else [])
        if part.text
    ).strip()


def _proposal_candidates(state: Any) -> dict[str, JiraDescriptionProposal]:
    raw_review = state.get(V6_REVIEW_BATCH_KEY)
    raw_advice = state.get(V6_ADVICE_BATCH_KEY)
    if not isinstance(raw_review, str) or not raw_review:
        raise RuntimeError("The Observer review is missing from this V6 turn.")
    if not isinstance(raw_advice, str) or not raw_advice:
        raise RuntimeError("The Advisor result is missing from this V6 turn.")

    review_batch = StoryReviewBatch.model_validate_json(raw_review)
    advice_batch = StoryAdviceBatch.model_validate_json(raw_advice)
    review_by_issue = {
        review.issue_id.strip().upper(): review
        for review in review_batch.reviews
    }
    advice_by_issue = {
        story.issue_id.strip().upper(): story
        for story in advice_batch.stories
    }
    if len(review_by_issue) != len(review_batch.reviews):
        raise ValueError("The Observer review contains duplicate issue keys.")
    if len(advice_by_issue) != len(advice_batch.stories):
        raise ValueError("The Advisor result contains duplicate issue keys.")
    if set(review_by_issue) != set(advice_by_issue):
        raise ValueError("The Advisor issue keys do not match the Observer review.")

    project_key = os.environ.get("JIRA_PROJECT_KEY", "AD").strip()
    proposals = {}
    for issue_key, advice in advice_by_issue.items():
        suggested_description = advice.suggested_description
        if (
            not isinstance(suggested_description, str)
            or not suggested_description.strip()
            or suggested_description.strip()
            == review_by_issue[issue_key].description.strip()
        ):
            continue
        proposals[issue_key] = create_proposal(
            issue_key,
            review_by_issue[issue_key].description,
            suggested_description,
            project_key,
        )
    return proposals


def _stage_proposal(state: Any, issue_key: str) -> JiraDescriptionProposal:
    proposals = _proposal_candidates(state)
    normalized_key = issue_key.strip().upper()
    try:
        proposal = proposals[normalized_key]
    except KeyError as exc:
        raise ValueError(
            f"No suggested description change is available for {normalized_key}."
        ) from exc
    state[PENDING_PROPOSAL_STATE_KEY] = proposal.model_dump_json()
    state[V6_CANDIDATE_ISSUES_KEY] = ""
    state[FLOW_ACTION_STATE_KEY] = "awaiting_approval"
    return proposal


def before_agent_callback(callback_context: CallbackContext) -> None:
    """Validate exact approval/rejection commands before model routing."""
    state = callback_context.state
    pending_raw = state.get(PENDING_PROPOSAL_STATE_KEY)
    user_text = _user_text(callback_context)
    state[APPROVED_PROPOSAL_STATE_KEY] = ""
    state[V6_EXECUTION_RESULT_KEY] = ""

    if isinstance(pending_raw, str) and pending_raw:
        proposal = JiraDescriptionProposal.model_validate_json(pending_raw)
        try:
            proposal.ensure_current()
        except ValueError:
            state[PENDING_PROPOSAL_STATE_KEY] = ""
            state[FLOW_ACTION_STATE_KEY] = "proposal_expired"
            return
        approval_match = _APPROVAL_COMMAND.fullmatch(user_text)
        rejection_match = _REJECTION_COMMAND.fullmatch(user_text)
        if approval_match:
            if approval_match.group(1).upper() != proposal.approval_id:
                state[FLOW_ACTION_STATE_KEY] = "approval_mismatch"
                return
            approved = proposal.model_copy(
                update={"approved_at": datetime.now(timezone.utc)}
            )
            approved.ensure_approved()
            state[APPROVED_PROPOSAL_STATE_KEY] = approved.model_dump_json()
            state[FLOW_ACTION_STATE_KEY] = "approved"
            return
        if rejection_match:
            if rejection_match.group(1).upper() != proposal.approval_id:
                state[FLOW_ACTION_STATE_KEY] = "approval_mismatch"
                return
            state[PENDING_PROPOSAL_STATE_KEY] = ""
            state[FLOW_ACTION_STATE_KEY] = "rejected"
            return
        state[FLOW_ACTION_STATE_KEY] = "awaiting_approval"
        return

    candidate_raw = state.get(V6_CANDIDATE_ISSUES_KEY)
    if isinstance(candidate_raw, str) and candidate_raw:
        candidate_keys = json.loads(candidate_raw)
        if not isinstance(candidate_keys, list) or not all(
            isinstance(key, str) for key in candidate_keys
        ):
            raise RuntimeError("V6 has invalid pending issue-selection state.")
        selected_key = user_text.strip().upper()
        if _CANCEL_SELECTION.fullmatch(user_text):
            state[V6_CANDIDATE_ISSUES_KEY] = ""
            state[V6_ADVICE_BATCH_KEY] = ""
            state[FLOW_ACTION_STATE_KEY] = "cancelled"
        elif selected_key in candidate_keys:
            _stage_proposal(state, selected_key)
        else:
            state[FLOW_ACTION_STATE_KEY] = "approval_choice"
        return

    state[PENDING_PROPOSAL_STATE_KEY] = ""
    if _APPROVAL_COMMAND.fullmatch(user_text) or _REJECTION_COMMAND.fullmatch(
        user_text
    ):
        state[FLOW_ACTION_STATE_KEY] = "no_pending_proposal"
    elif _AFFIRMATIVE_WITHOUT_CODE.fullmatch(user_text):
        state[FLOW_ACTION_STATE_KEY] = "restart_advice"
    elif _CANCEL_SELECTION.fullmatch(user_text):
        state[FLOW_ACTION_STATE_KEY] = "cancelled"
    else:
        state[V6_REVIEW_BATCH_KEY] = ""
        state[V6_ADVICE_BATCH_KEY] = ""
        state[V6_V4_REPORT_KEY] = ""
        state[V6_USER_REQUEST_KEY] = user_text
        state[V6_CANDIDATE_ISSUES_KEY] = ""
        state[FLOW_ACTION_STATE_KEY] = "normal"


def orchestrator_instruction(context: ReadonlyContext) -> str:
    action = context.state.get(FLOW_ACTION_STATE_KEY, "normal")
    if action == "restart_advice":
        return (
            "There is no active approval proposal. The user affirmed that they "
            "want the prior suggestion applied; rerun Observer and Advisor for "
            "the issue in conversation history. The application will present an "
            "approval proposal automatically after V5. Do not ask whether to "
            "prepare it and do not call the executor."
        )
    if action == "approval_choice":
        return (
            "The advice contains proposed descriptions for multiple Jira "
            "issues. Do not call tools. Ask the user to reply with exactly one "
            "issue key from the available choices, or `CANCEL`."
        )
    if action == "approved":
        return (
            "The user explicitly approved the exact pending proposal. Call only "
            "the jira_executor_v7 tool with a short instruction to execute the "
            "approved proposal. Do not call the observer, advisor, or proposal "
            "tool, and do not modify any proposal fields."
        )
    if action == "rejected":
        return (
            "The user rejected the pending proposal. Confirm that no Jira change "
            "was made. Do not call any tools."
        )
    if action == "awaiting_approval":
        return (
            "A Jira change proposal is pending. Do not call any tools or create "
            "a new proposal. Ask the user to reply with exactly `APPROVE "
            "<approval ID>` or `REJECT <approval ID>`; `GO AHEAD <approval ID>` "
            "and `NO GO <approval ID>` are also accepted."
        )
    if action == "approval_mismatch":
        return (
            "The approval or rejection ID did not match the pending proposal. "
            "Do not call any tools. Ask the user to use the exact ID displayed "
            "with the proposal."
        )
    if action == "proposal_expired":
        return (
            "The pending approval expired. Confirm that no Jira change was made "
            "and ask the user to request a fresh review and proposal."
        )
    if action == "no_pending_proposal":
        return (
            "There is no pending proposal to approve or reject. Do not call the "
            "executor. Explain that no approval is active and ask them to "
            "request a fresh review and advice."
        )
    if action == "no_suggested_description":
        return (
            "The Advisor did not provide a changed suggested description. "
            "Summarize its advice; do not call the executor."
        )
    if action == "cancelled":
        return "Selection cancelled. No Jira change was made. Do not call tools."
    if action == "executed":
        return (
            "The approved proposal was executed successfully. Confirm the Jira "
            "issue key and that only its description was updated. Do not call "
            "any additional tools."
        )
    return _INSTRUCTION


def _render_proposal(proposal: JiraDescriptionProposal) -> str:
    return (
        "Human approval is required before Jira is changed.\n"
        f"Issue: {proposal.issue_key}\n"
        "Field: description\n"
        f"Approval ID: {proposal.approval_id}\n\n"
        "Current description:\n"
        f"{proposal.expected_description}\n\n"
        "Proposed description:\n"
        f"{proposal.new_description}\n\n"
        f"To approve this exact change, reply `APPROVE {proposal.approval_id}` "
        f"(or `GO AHEAD {proposal.approval_id}`). To reject it, reply "
        f"`REJECT {proposal.approval_id}` (or `NO GO {proposal.approval_id}`). "
        "The approval expires after 20 minutes."
    )


def _parse_advice_batch(advice_text: str) -> StoryAdviceBatch:
    try:
        return StoryAdviceBatch.model_validate_json(advice_text)
    except ValidationError as validation_error:
        decoder = json.JSONDecoder()
        for offset, character in enumerate(advice_text):
            if character != "{":
                continue
            try:
                candidate, _ = decoder.raw_decode(advice_text, offset)
            except json.JSONDecodeError:
                continue
            try:
                return StoryAdviceBatch.model_validate(candidate)
            except ValidationError:
                continue
        raise ValueError(
            "V5 returned no valid StoryAdviceBatch JSON for approval."
        ) from validation_error


def _find_advice_batch(value: Any) -> StoryAdviceBatch | None:
    if isinstance(value, StoryAdviceBatch):
        return value
    if isinstance(value, str):
        try:
            return _parse_advice_batch(value)
        except ValueError:
            return None
    if isinstance(value, dict):
        try:
            return StoryAdviceBatch.model_validate(value)
        except ValidationError:
            for nested_value in value.values():
                found = _find_advice_batch(nested_value)
                if found is not None:
                    return found
    elif isinstance(value, list):
        for nested_value in value:
            found = _find_advice_batch(nested_value)
            if found is not None:
                return found
    return None


def _tool_response_is_error(value: Any) -> bool:
    if isinstance(value, dict):
        if value.get("error") or value.get("isError") is True:
            return True
        return any(_tool_response_is_error(item) for item in value.values())
    if isinstance(value, list):
        return any(_tool_response_is_error(item) for item in value)
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("Error:"):
            return True
        try:
            return _tool_response_is_error(json.loads(stripped))
        except json.JSONDecodeError:
            return False
    return False


def _executor_confirmed(response: Any, proposal: JiraDescriptionProposal) -> bool:
    expected_text = (
        f"Updated the description for {proposal.issue_key} in Jira. "
        f"Approval ID: {proposal.approval_id}."
    )
    if isinstance(response, str):
        stripped = response.strip()
        if stripped == expected_text:
            return True
        try:
            return _executor_confirmed(json.loads(stripped), proposal)
        except json.JSONDecodeError:
            return False
    if isinstance(response, dict):
        if (
            response.get("updated") is True
            and response.get("issue_key") == proposal.issue_key
            and response.get("approval_id") == proposal.approval_id
        ):
            return True
        return any(
            _executor_confirmed(value, proposal)
            for value in response.values()
        )
    if isinstance(response, list):
        return any(_executor_confirmed(value, proposal) for value in response)
    return False


def before_tool_callback(
    tool: BaseTool,
    tool_args: dict[str, Any],
    callback_context: CallbackContext,
) -> dict[str, Any] | None:
    action = callback_context.state.get(FLOW_ACTION_STATE_KEY, "normal")
    tool_name = tool.name.rsplit("__", maxsplit=1)[-1]
    if tool_name == "jira_executor_v7":
        if action == "approved":
            return None
        reason = "V7 can run only after an exact human approval."
    elif action in {"normal", "restart_advice"} and tool_name in {
        "jira_observer_v4",
        "jira_advisor_v5",
    }:
        return None
    elif action != "normal":
        reason = f"Tool {tool.name} is not permitted while the flow is {action}."
    else:
        reason = f"V6 is not authorized to call {tool.name}."

    _LOGGER.warning("Blocked tool %s: %s", tool.name, reason)
    return {"error": reason}


async def after_tool_callback(
    tool: BaseTool,
    tool_args: dict[str, Any],
    callback_context: CallbackContext,
    tool_response: dict[str, Any],
) -> None:
    tool_name = tool.name.rsplit("__", maxsplit=1)[-1]
    if tool_name == "jira_advisor_v5":
        if callback_context.state.get(FLOW_ACTION_STATE_KEY) not in {
            "normal",
            "restart_advice",
        }:
            return
        if _tool_response_is_error(tool_response):
            return
        advice_batch = _find_advice_batch(tool_response)
        if advice_batch is None:
            raise RuntimeError("V5 returned no valid structured advice to V6.")
        callback_context.state[V6_ADVICE_BATCH_KEY] = (
            advice_batch.model_dump_json()
        )
        proposals = _proposal_candidates(callback_context.state)
        requested = callback_context.state.get(V6_USER_REQUEST_KEY, "")
        requested_keys = set(
            re.findall(r"\b[A-Z][A-Z0-9_]*-[0-9]+\b", str(requested).upper())
        )
        selected_keys = requested_keys.intersection(proposals)
        if len(selected_keys) == 1:
            _stage_proposal(callback_context.state, selected_keys.pop())
        elif len(proposals) == 1:
            _stage_proposal(
                callback_context.state,
                next(iter(proposals)),
            )
        elif proposals:
            callback_context.state[V6_CANDIDATE_ISSUES_KEY] = json.dumps(
                list(proposals),
                separators=(",", ":"),
            )
            callback_context.state[FLOW_ACTION_STATE_KEY] = "approval_choice"
        else:
            callback_context.state[FLOW_ACTION_STATE_KEY] = (
                "no_suggested_description"
            )
        return
    if tool_name != "jira_executor_v7":
        return
    if _tool_response_is_error(tool_response):
        return
    raw_approved = callback_context.state.get(APPROVED_PROPOSAL_STATE_KEY)
    if not isinstance(raw_approved, str) or not raw_approved:
        raise RuntimeError("V6 lost the approved proposal after V7 execution.")
    proposal = JiraDescriptionProposal.model_validate_json(raw_approved)
    if not _executor_confirmed(tool_response, proposal):
        return
    callback_context.state[V6_EXECUTION_RESULT_KEY] = (
        f"Updated the description for {proposal.issue_key} in Jira. "
        f"Approval ID: {proposal.approval_id}."
    )
    callback_context.state[PENDING_PROPOSAL_STATE_KEY] = ""
    callback_context.state[APPROVED_PROPOSAL_STATE_KEY] = ""
    callback_context.state[FLOW_ACTION_STATE_KEY] = "executed"


def orchestrator_after_agent_callback(
    callback_context: CallbackContext,
) -> types.Content | None:
    action = callback_context.state.get(FLOW_ACTION_STATE_KEY)
    pending_raw = callback_context.state.get(PENDING_PROPOSAL_STATE_KEY)
    if isinstance(pending_raw, str) and pending_raw:
        proposal = JiraDescriptionProposal.model_validate_json(pending_raw)
        if action in {
            "normal",
            "awaiting_approval",
            "approval_mismatch",
        }:
            return types.Content(
                role="model",
                parts=[types.Part(text=_render_proposal(proposal))],
            )
    if action == "approval_choice":
        candidate_raw = callback_context.state.get(V6_CANDIDATE_ISSUES_KEY)
        candidate_keys = json.loads(candidate_raw) if isinstance(candidate_raw, str) else []
        return types.Content(
            role="model",
            parts=[
                types.Part(
                    text=(
                        "I have advice for multiple Jira stories. Which single "
                        "story description should I submit for approval? Choose "
                        + ", ".join(candidate_keys)
                        + ". Reply CANCEL to stop."
                    )
                )
            ],
        )
    if action == "rejected":
        return types.Content(
            role="model",
            parts=[
                types.Part(
                    text="Proposal rejected. No Jira change was made."
                )
            ],
        )
    if action == "proposal_expired":
        return types.Content(
            role="model",
            parts=[
                types.Part(
                    text=(
                        "The approval proposal expired. No Jira change was made; "
                        "request a fresh review and proposal."
                    )
                )
            ],
        )
    if action == "no_suggested_description":
        return types.Content(
            role="model",
            parts=[
                types.Part(
                    text=(
                        "V5 provided advice but no changed suggested description. "
                        "No approval or Jira update is pending."
                    )
                )
            ],
        )
    if action == "cancelled":
        return types.Content(
            role="model",
            parts=[
                types.Part(
                    text="Selection cancelled. No Jira change was made."
                )
            ],
        )
    if action == "approved":
        callback_context.state[APPROVED_PROPOSAL_STATE_KEY] = ""
        callback_context.state[FLOW_ACTION_STATE_KEY] = "awaiting_approval"
        return types.Content(
            role="model",
            parts=[
                types.Part(
                    text=(
                        "V7 did not confirm completion. The Jira issue's final "
                        "state is unknown; inspect it before attempting another "
                        "update. No successful update is being reported."
                    )
                )
            ],
        )
    if action == "executed":
        result = callback_context.state.get(V6_EXECUTION_RESULT_KEY)
        if isinstance(result, str) and result:
            return types.Content(role="model", parts=[types.Part(text=result)])
        raise RuntimeError("V6 has no verified result for the completed execution.")
    return None


async def _after_v4_agent_callback(
    callback_context: CallbackContext,
) -> types.Content:
    """Keep V4's report side effects but expose only its validated JSON to V6."""
    v4_response = await v4_after_agent_callback(callback_context)
    if not v4_response.parts:
        raise RuntimeError("V4 returned no review data to the orchestrator.")
    raw_review = next(
        (part.text for part in reversed(v4_response.parts) if part.text),
        None,
    )
    if raw_review is None:
        raise RuntimeError("V4 returned no structured review JSON to V6.")

    review_batch = StoryReviewBatch.model_validate_json(raw_review)
    callback_context.state[V6_REVIEW_BATCH_KEY] = review_batch.model_dump_json()
    callback_context.state[V6_V4_REPORT_KEY] = next(
        (part.text for part in v4_response.parts if part.text),
        "",
    )
    return types.Content(
        role="model",
        parts=[types.Part(text=review_batch.model_dump_json())],
    )


def _build_v5_request_parts(
    invocation_context: InvocationContext,
    _agent_name: str,
    convert_part: GenAIPartToA2APartConverter,
) -> tuple[list[A2APart], str | None]:
    """Send only the validated V4 batch to V5, ignoring model-generated text."""
    raw_batch = invocation_context.session.state.get(V6_REVIEW_BATCH_KEY)
    if not isinstance(raw_batch, str) or not raw_batch:
        raise RuntimeError(
            "There is no validated V4 review batch available for V5."
        )

    review_batch = StoryReviewBatch.model_validate_json(raw_batch)
    if not review_batch.reviews:
        raise RuntimeError("The V4 review batch contains no stories for advice.")

    converted = convert_part(
        types.Part(text=review_batch.model_dump_json())
    )
    if converted is None:
        raise RuntimeError("V6 could not encode the V4 review for V5.")
    parts = converted if isinstance(converted, list) else [converted]
    if not parts:
        raise RuntimeError("V6 could not encode the V4 review for V5.")
    return parts, None


_v4_orchestrator_agent = v4_root_agent.model_copy(
    update={"after_agent_callback": _after_v4_agent_callback}
)
_v4_orchestrator_tool = AgentTool(
    agent=_v4_orchestrator_agent,
    skip_summarization=False,
)
_v5_remote_agent = RemoteA2aAgent(
    name="jira_advisor_v5",
    agent_card=V5_AGENT_CARD_URL,
    context_builder=_build_v5_request_parts,
    description=(
        "Provide story-improvement advice based on the V4 review completed in "
        "this V6 turn. This A2A agent does not retrieve Jira issues."
    ),
)


root_agent = Agent(
    name="jira_orchestrator_v6",
    model="gemini-3.5-flash-lite",
    description=(
        "Route Jira story review and advice through the Observer and Advisor, "
        "request human approval, then delegate approved changes to the V7 executor."
    ),
    instruction=orchestrator_instruction,
    before_agent_callback=before_agent_callback,
    before_tool_callback=before_tool_callback,
    after_tool_callback=after_tool_callback,
    after_agent_callback=orchestrator_after_agent_callback,
    tools=[
        _v4_orchestrator_tool,
        AgentTool(agent=_v5_remote_agent, skip_summarization=False),
        AgentTool(agent=v7_root_agent, skip_summarization=False),
    ],
)

"""ADK Jira agent with structured reviews and GCS audit logging."""

import json
import re
from pathlib import Path

from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.tools.base_tool import BaseTool
from google.genai import types

from google.adk.tools.mcp_tool.mcp_session_manager import (
    StreamableHTTPConnectionParams,
)
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset

try:
    from jira_app_v3.report import (
        StoryReviewBatch,
        batch_report_filename,
        render_report_html,
    )
except ModuleNotFoundError as exc:
    if exc.name != "jira_app_v3":
        raise
    from main.jira_app_v3.report import (
        StoryReviewBatch,
        batch_report_filename,
        render_report_html,
    )

from .gcs_logging import (
    GCS_BUCKET_NAME,
    log_event,
    safe_path_segment,
    upload_html_report,
)

_CONTEXT_PATH = Path(__file__).with_name("context.md")
_INSTRUCTION = _CONTEXT_PATH.read_text(encoding="utf-8").strip()
if not _INSTRUCTION:
    raise RuntimeError(f"Agent context file is empty: {_CONTEXT_PATH}")

REPORT_DIR = Path(__file__).with_name("reports")
STORY_REVIEW_OUTPUT_KEY = "jira_story_review_v4"
STORY_REVIEW_REQUEST_KEY = "jira_story_review_v4_request"
STORY_REVIEW_ARTIFACT_KEY = "jira_story_review_v4_artifact"
RETRIEVED_ISSUES_KEY = "jira_story_review_v4_retrieved_issues"
RETRIEVAL_METADATA_KEY = "jira_story_review_v4_retrieval_metadata"


def _canonical_issue_id(issue_id: str) -> str:
    match = re.fullmatch(r"([A-Z][A-Z0-9_]*-)([0-9]+)", issue_id.strip().upper())
    if not match:
        return issue_id.strip().upper()
    return f"{match.group(1)}{int(match.group(2))}"


def _extract_jira_result(tool_response: dict[str, object]) -> dict[str, object] | None:
    """Unwrap structured or text-encoded MCP tool results."""
    candidates = [
        tool_response,
        tool_response.get("structuredContent"),
        tool_response.get("structured_content"),
        tool_response.get("result"),
    ]
    for candidate in candidates:
        if isinstance(candidate, dict) and (
            isinstance(candidate.get("key"), str)
            or isinstance(candidate.get("issues"), list)
        ):
            return candidate

    content = tool_response.get("content")
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                continue
            try:
                decoded = json.loads(item["text"])
            except json.JSONDecodeError:
                continue
            if isinstance(decoded, dict) and (
                isinstance(decoded.get("key"), str)
                or isinstance(decoded.get("issues"), list)
            ):
                return decoded
    return None


async def before_agent_callback(callback_context: CallbackContext) -> None:
    """Capture and log the user request before clearing stale turn data."""
    user_content = callback_context.user_content
    user_query = "\n".join(
        part.text
        for part in (user_content.parts if user_content else [])
        if part.text
    )
    callback_context.state[STORY_REVIEW_REQUEST_KEY] = user_query
    callback_context.state[STORY_REVIEW_OUTPUT_KEY] = ""
    callback_context.state[STORY_REVIEW_ARTIFACT_KEY] = ""
    callback_context.state[RETRIEVED_ISSUES_KEY] = []
    callback_context.state[RETRIEVAL_METADATA_KEY] = None
    await log_event(
        callback_context,
        "agent.before",
        {"user_query": user_query},
    )


async def before_model_callback(
    callback_context: CallbackContext,
    llm_request: LlmRequest,
) -> None:
    await log_event(
        callback_context,
        "model.request",
        {"request": llm_request},
    )


async def after_model_callback(
    callback_context: CallbackContext,
    llm_response: LlmResponse,
) -> None:
    await log_event(
        callback_context,
        "model.response",
        {"response": llm_response},
    )


async def on_model_error_callback(
    callback_context: CallbackContext,
    llm_request: LlmRequest,
    error: Exception,
) -> None:
    await log_event(
        callback_context,
        "model.error",
        {
            "request": llm_request,
            "error_type": type(error).__name__,
            "error": str(error),
        },
    )


async def before_tool_callback(
    tool: BaseTool,
    tool_args: dict[str, object],
    callback_context: CallbackContext,
) -> None:
    await log_event(
        callback_context,
        "tool.before",
        {"tool_name": tool.name, "arguments": tool_args},
    )


async def after_tool_callback(
    tool: BaseTool,
    tool_args: dict[str, object],
    callback_context: CallbackContext,
    tool_response: dict[str, object],
) -> None:
    tool_name = tool.name.rsplit("__", maxsplit=1)[-1]
    if tool_name in {"jira_get_issue", "jira_search", "jira_get_issues"}:
        jira_result = _extract_jira_result(tool_response)
        if jira_result is None:
            raise RuntimeError(
                f"Jira tool {tool.name} returned no structured issue data."
            )

    if tool_name == "jira_get_issue":
        retrieved_issues = callback_context.state.get(RETRIEVED_ISSUES_KEY, [])
        if not isinstance(retrieved_issues, list):
            retrieved_issues = []
        if isinstance(jira_result.get("key"), str):
            retrieved_issues.append(jira_result)
        else:
            raise RuntimeError(
                f"Jira tool {tool.name} returned an issue without its key."
            )
        callback_context.state[RETRIEVED_ISSUES_KEY] = retrieved_issues
        callback_context.state[RETRIEVAL_METADATA_KEY] = {
            "total": len(retrieved_issues),
            "missing_issue_keys": [],
        }
    elif tool_name in {"jira_search", "jira_get_issues"}:
        issues = jira_result.get("issues")
        if not isinstance(issues, list):
            raise RuntimeError(
                f"Jira tool {tool.name} returned an invalid issues list."
            )
        callback_context.state[RETRIEVED_ISSUES_KEY] = issues
        callback_context.state[RETRIEVAL_METADATA_KEY] = {
            "total": jira_result.get("total", jira_result.get("count")),
            "missing_issue_keys": jira_result.get("missing_issue_keys", []),
        }

    await log_event(
        callback_context,
        "tool.after",
        {
            "tool_name": tool.name,
            "arguments": tool_args,
            "response": tool_response,
        },
    )


async def on_tool_error_callback(
    tool: BaseTool,
    tool_args: dict[str, object],
    callback_context: CallbackContext,
    error: Exception,
) -> None:
    await log_event(
        callback_context,
        "tool.error",
        {
            "tool_name": tool.name,
            "arguments": tool_args,
            "error_type": type(error).__name__,
            "error": str(error),
        },
    )


async def after_agent_callback(
    callback_context: CallbackContext,
) -> types.Content:
    """Save local and GCS reports, then log the completed review."""
    raw_review = callback_context.state.get(STORY_REVIEW_OUTPUT_KEY)
    if raw_review is None:
        raise RuntimeError("The agent did not produce structured story review data.")
    if isinstance(raw_review, StoryReviewBatch):
        batch = raw_review
    elif isinstance(raw_review, dict):
        batch = StoryReviewBatch.model_validate(raw_review)
    elif isinstance(raw_review, str):
        batch = StoryReviewBatch.model_validate_json(raw_review)
    else:
        raise RuntimeError(
            "The agent produced story review data in an unsupported format: "
            f"{type(raw_review).__name__}."
        )

    retrieved_issues = callback_context.state.get(RETRIEVED_ISSUES_KEY)
    retrieval_metadata = callback_context.state.get(RETRIEVAL_METADATA_KEY)
    if not isinstance(retrieved_issues, list) or not isinstance(
        retrieval_metadata, dict
    ):
        raise RuntimeError(
            "No Jira issue retrieval data was captured for this review."
        )

    actual_issues = {
        _canonical_issue_id(issue["key"]): issue["key"]
        for issue in retrieved_issues
        if isinstance(issue, dict) and isinstance(issue.get("key"), str)
    }
    reviewed_issues = {}
    for review in batch.reviews:
        canonical_key = _canonical_issue_id(review.issue_id)
        if canonical_key in reviewed_issues:
            raise RuntimeError(
                f"The structured review contains duplicate issue {review.issue_id}."
            )
        reviewed_issues[canonical_key] = review

    missing_reviews = set(actual_issues) - set(reviewed_issues)
    unexpected_reviews = set(reviewed_issues) - set(actual_issues)
    if missing_reviews or unexpected_reviews:
        details = []
        if missing_reviews:
            details.append(
                "missing reviews for Jira results "
                + ", ".join(actual_issues[key] for key in sorted(missing_reviews))
            )
        if unexpected_reviews:
            details.append(
                "reviews for issues not returned by Jira "
                + ", ".join(sorted(unexpected_reviews))
            )
        raise RuntimeError(
            "Structured story review is inconsistent: " + "; ".join(details)
        )

    batch = StoryReviewBatch.model_validate(
        batch.model_dump()
        | {
            "reviews": [
                reviewed_issues[_canonical_issue_id(issue["key"])].model_copy(
                    update={"issue_id": issue["key"]}
                )
                for issue in retrieved_issues
                if isinstance(issue, dict) and isinstance(issue.get("key"), str)
            ],
            "search_total": (
                retrieval_metadata.get("total")
                if isinstance(retrieval_metadata.get("total"), int)
                and not isinstance(retrieval_metadata.get("total"), bool)
                else len(retrieved_issues)
            ),
            "missing_issue_keys": retrieval_metadata.get("missing_issue_keys", []),
        }
    )

    session_id = safe_path_segment(callback_context.session.id)
    base_filename = batch_report_filename(batch)
    report = render_report_html(batch)
    gcs_object_name, dated_filename = await upload_html_report(
        session_id,
        base_filename,
        report,
    )
    report_directory = REPORT_DIR / session_id
    report_directory.mkdir(parents=True, exist_ok=True)
    report_path = report_directory / dated_filename
    report_path.write_text(report, encoding="utf-8")

    artifact_name = f"{session_id}/{dated_filename}"
    artifact_version = await callback_context.save_artifact(
        artifact_name,
        types.Part.from_bytes(
            data=report.encode("utf-8"),
            mime_type="text/html",
        ),
        custom_metadata={
            "artifact_type": "jira_story_review",
            "issue_count": len(batch.reviews),
            "overall_status": batch.overall_status or "NO_RESULTS",
            "gcs_object": gcs_object_name,
        },
    )
    callback_context.state[STORY_REVIEW_ARTIFACT_KEY] = artifact_name
    report_metadata = {
        "issue_ids": [review.issue_id for review in batch.reviews],
        "issue_count": len(batch.reviews),
        "overall_status": batch.overall_status or "NO_RESULTS",
        "local_path": str(report_path),
        "gcs_object": gcs_object_name,
        "artifact_version": artifact_version,
    }
    response_text = (
        f"Interactive report saved to {report_path}. "
        f"GCS report: gs://{GCS_BUCKET_NAME}/{gcs_object_name}. "
        "Open the local .html file in a browser to render it; "
        "ADK Web downloads HTML artifacts rather than previewing them."
    )
    await log_event(callback_context, "html_report.saved", report_metadata)
    await log_event(
        callback_context,
        "agent.after",
        {
            "response": response_text,
            "report": report_metadata,
            "missing_issue_keys": batch.missing_issue_keys,
            "search_total": batch.search_total,
        },
    )
    return types.Content(
        role="model",
        parts=[
            types.Part(text=response_text),
            types.Part(text=batch.model_dump_json(indent=2)),
        ],
    )


root_agent = Agent(
    name="jira_observer_v4",
    model="gemini-3.5-flash-lite",
    description=(
        "Observe and review Jira user stories without modifying them; store "
        "timestamped GCS audit logs and reports."
    ),
    instruction=_INSTRUCTION,
    tools=[
        McpToolset(
            connection_params=StreamableHTTPConnectionParams(
                url="http://127.0.0.1:8765/mcp",
            ),
            tool_filter=["jira_search", "jira_get_issue", "jira_get_issues"],
        )
    ],
    output_schema=StoryReviewBatch,
    output_key=STORY_REVIEW_OUTPUT_KEY,
    before_agent_callback=before_agent_callback,
    after_agent_callback=after_agent_callback,
    before_model_callback=before_model_callback,
    after_model_callback=after_model_callback,
    on_model_error_callback=on_model_error_callback,
    before_tool_callback=before_tool_callback,
    after_tool_callback=after_tool_callback,
    on_tool_error_callback=on_tool_error_callback,
)

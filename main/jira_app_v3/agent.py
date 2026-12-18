"""ADK Jira agent that saves Pydantic reviews as interactive HTML artifacts."""

from pathlib import Path

from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.genai import types

from google.adk.tools.mcp_tool.mcp_session_manager import (
    StreamableHTTPConnectionParams,
)
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset

from .report import StoryReviewBatch, batch_report_filename, render_report_html

REPORT_DIR = Path(__file__).with_name("reports")
STORY_REVIEW_OUTPUT_KEY = "jira_story_review"
STORY_REVIEW_REQUEST_KEY = "jira_story_review_request"
STORY_REVIEW_ARTIFACT_KEY = "jira_story_review_artifact"

_CONTEXT_PATH = Path(__file__).with_name("context.md")
_INSTRUCTION = _CONTEXT_PATH.read_text(encoding="utf-8").strip()
if not _INSTRUCTION:
    raise RuntimeError(f"Agent context file is empty: {_CONTEXT_PATH}")


def before_agent_callback(callback_context: CallbackContext) -> None:
    """Capture this request and clear any structured result from a prior turn."""
    user_content = callback_context.user_content
    callback_context.state[STORY_REVIEW_REQUEST_KEY] = "\n".join(
        part.text
        for part in (user_content.parts if user_content else [])
        if part.text
    )
    callback_context.state[STORY_REVIEW_OUTPUT_KEY] = ""
    callback_context.state[STORY_REVIEW_ARTIFACT_KEY] = ""


async def after_agent_callback(
    callback_context: CallbackContext,
) -> types.Content:
    """Validate the Pydantic result and save its interactive HTML report."""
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

    filename = batch_report_filename(batch)
    report = render_report_html(batch)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report_path = REPORT_DIR / filename
    report_path.write_text(report, encoding="utf-8")
    version = await callback_context.save_artifact(
        filename,
        types.Part.from_bytes(
            data=report.encode("utf-8"),
            mime_type="text/html",
        ),
        custom_metadata={
            "artifact_type": "jira_story_review",
            "issue_count": len(batch.reviews),
            "overall_status": batch.overall_status or "NO_RESULTS",
        },
    )
    callback_context.state[STORY_REVIEW_ARTIFACT_KEY] = filename
    return types.Content(
        role="model",
        parts=[
            types.Part(
                text=(
                    f"Interactive HTML report saved to {report_path} "
                    f"(artifact version {version}). Open the .html file from "
                    "that path in a browser to render it; ADK Web downloads "
                    "HTML artifacts as files rather than previewing them."
                )
            )
        ],
    )


root_agent = Agent(
    name="jira_agent_v3",
    model="gemini-3.5-flash-lite",
    description=(
        "Review Jira user stories and create downloadable interactive HTML reports."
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
)

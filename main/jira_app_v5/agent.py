"""A2A advisory ADK agent consuming structured V4 review results."""

from pathlib import Path

from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.genai import types
from pydantic import ValidationError

try:
    from jira_app_v3.report import StoryReview, StoryReviewBatch
except ModuleNotFoundError as exc:
    if exc.name != "jira_app_v3":
        raise
    from main.jira_app_v3.report import StoryReview, StoryReviewBatch

try:
    from jira_app_v4.gcs_logging import (
        GCS_BUCKET_NAME,
        safe_path_segment,
        upload_html_report,
    )
except ModuleNotFoundError as exc:
    if exc.name != "jira_app_v4":
        raise
    from main.jira_app_v4.gcs_logging import (
        GCS_BUCKET_NAME,
        safe_path_segment,
        upload_html_report,
    )

from .advice import (
    StoryAdviceBatch,
    advice_report_filename,
    render_advice_html,
)

_CONTEXT_PATH = Path(__file__).with_name("context.md")
_INSTRUCTION = _CONTEXT_PATH.read_text(encoding="utf-8").strip()
if not _INSTRUCTION:
    raise RuntimeError(f"Agent context file is empty: {_CONTEXT_PATH}")

ADVICE_OUTPUT_KEY = "jira_story_advice_v5"
ADVICE_INPUT_KEY = "jira_story_advice_v5_input"
ADVICE_INPUT_ERROR_KEY = "jira_story_advice_v5_input_error"


def _source_statuses(review: StoryReview) -> dict[str, str]:
    return {
        "valid_description": review.valid_description.status,
        "gherkin_format": review.gherkin_format.status,
        "independent": review.invest.independent.status,
        "negotiable": review.invest.negotiable.status,
        "valuable": review.invest.valuable.status,
        "estimable": review.invest.estimable.status,
        "small": review.invest.small.status,
        "testable": review.invest.testable.status,
        "story_points": review.story_points.status,
    }


def before_agent_callback(
    callback_context: CallbackContext,
) -> types.Content | None:
    """Validate the V4 JSON payload received from an A2A caller."""
    callback_context.state[ADVICE_OUTPUT_KEY] = ""
    callback_context.state[ADVICE_INPUT_KEY] = ""
    callback_context.state[ADVICE_INPUT_ERROR_KEY] = ""

    user_content = callback_context.user_content
    user_input = "\n".join(
        part.text
        for part in (user_content.parts if user_content else [])
        if part.text
    ).strip()
    if user_input.startswith("```") and user_input.endswith("```"):
        user_input = user_input.split("\n", maxsplit=1)[-1][:-3].strip()

    try:
        review_batch = StoryReviewBatch.model_validate_json(user_input)
    except (ValidationError, ValueError):
        message = (
            "V5 expects the V4 review JSON as its request. Send the "
            "StoryReviewBatch object with a non-empty `reviews` array."
        )
        callback_context.state[ADVICE_INPUT_ERROR_KEY] = message
        return types.Content(role="model", parts=[types.Part(text=message)])

    if not review_batch.reviews:
        message = "V4 returned no reviewed stories; V5 has nothing to advise on."
        callback_context.state[ADVICE_INPUT_ERROR_KEY] = message
        return types.Content(role="model", parts=[types.Part(text=message)])

    callback_context.state[ADVICE_INPUT_KEY] = review_batch.model_dump_json()
    return None


async def after_agent_callback(
    callback_context: CallbackContext,
) -> types.Content:
    """Validate advice against the V4 input and save an HTML report."""
    input_error = callback_context.state.get(ADVICE_INPUT_ERROR_KEY)
    if isinstance(input_error, str) and input_error:
        return types.Content(role="model", parts=[types.Part(text=input_error)])

    raw_input = callback_context.state.get(ADVICE_INPUT_KEY)
    if not isinstance(raw_input, str) or not raw_input:
        raise RuntimeError("Validated V4 review input is missing from this turn.")
    source_batch = StoryReviewBatch.model_validate_json(raw_input)

    raw_advice = callback_context.state.get(ADVICE_OUTPUT_KEY)
    if isinstance(raw_advice, StoryAdviceBatch):
        advice_batch = raw_advice
    elif isinstance(raw_advice, dict):
        advice_batch = StoryAdviceBatch.model_validate(raw_advice)
    elif isinstance(raw_advice, str):
        advice_batch = StoryAdviceBatch.model_validate_json(raw_advice)
    else:
        raise RuntimeError("The agent did not produce structured story advice.")

    advice_by_issue = {}
    for story in advice_batch.stories:
        issue_key = story.issue_id.strip().upper()
        if issue_key in advice_by_issue:
            raise RuntimeError(f"Duplicate advisory result for {story.issue_id}.")
        advice_by_issue[issue_key] = story

    source_by_issue = {
        review.issue_id.strip().upper(): review for review in source_batch.reviews
    }
    if len(source_by_issue) != len(source_batch.reviews):
        raise RuntimeError("The V4 input contains duplicate issue IDs.")
    missing = set(source_by_issue) - set(advice_by_issue)
    unexpected = set(advice_by_issue) - set(source_by_issue)
    if missing or unexpected:
        raise RuntimeError(
            "Advice does not match the V4 input issues. "
            f"Missing: {sorted(missing)}; unexpected: {sorted(unexpected)}."
        )

    corrected_stories = []
    for issue_key, review in source_by_issue.items():
        story = advice_by_issue[issue_key]
        statuses = _source_statuses(review)
        corrected_stories.append(
            story.model_copy(
                update={
                    "issue_id": review.issue_id,
                    "source_overall_status": review.overall_status,
                    "criteria": [
                        item.model_copy(
                            update={"source_status": statuses[item.criterion]}
                        )
                        for item in story.criteria
                    ],
                }
            )
        )
    advice_batch = StoryAdviceBatch.model_validate(
        {"stories": corrected_stories}
    )

    report = render_advice_html(advice_batch)
    session_id = safe_path_segment(callback_context.session.id)
    filename = advice_report_filename(advice_batch)
    gcs_object_name, _ = await upload_html_report(
        session_id,
        filename,
        report,
    )
    response_text = (
        f"V5 advice report saved to gs://{GCS_BUCKET_NAME}/{gcs_object_name}."
    )
    return types.Content(
        role="model",
        parts=[
            types.Part(text=response_text),
            types.Part(text=advice_batch.model_dump_json(indent=2)),
        ],
    )


root_agent = Agent(
    name="jira_advisor_v5",
    model="gemini-3.5-flash-lite",
    description=(
        "Advise on Jira user stories using structured review results supplied "
        "by an orchestrator."
    ),
    instruction=_INSTRUCTION,
    output_schema=StoryAdviceBatch,
    output_key=ADVICE_OUTPUT_KEY,
    before_agent_callback=before_agent_callback,
    after_agent_callback=after_agent_callback,
)

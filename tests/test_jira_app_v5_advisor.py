import asyncio
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from google.adk.a2a import _compat
from google.genai import types
from pydantic import ValidationError

from main.jira_app_v3.report import (
    CriterionResult,
    InvestAssessment,
    StoryReview,
    StoryReviewBatch,
)
from main.jira_app_v4.gcs_logging import GCS_BUCKET_NAME
from main.jira_app_v5.advice import (
    CriterionAdvice,
    StoryAdvice,
    StoryAdviceBatch,
    render_advice_html,
)
from main.jira_app_v5.agent import (
    ADVICE_INPUT_ERROR_KEY,
    ADVICE_INPUT_KEY,
    ADVICE_OUTPUT_KEY,
    after_agent_callback,
    before_agent_callback,
    root_agent,
)

_CRITERIA = (
    "valid_description",
    "gherkin_format",
    "independent",
    "negotiable",
    "valuable",
    "estimable",
    "small",
    "testable",
    "story_points",
)


def _source_batch() -> StoryReviewBatch:
    passed = CriterionResult(status="PASS", evidence="V4 passed this check.")
    failed = CriterionResult(
        status="FAILED",
        evidence="V4 found missing acceptance behavior.",
    )
    return StoryReviewBatch(
        reviews=[
            StoryReview(
                issue_id="AD-1",
                description="As a user, I can reset my password.",
                valid_description=passed,
                gherkin_format=failed,
                invest=InvestAssessment(
                    independent=passed,
                    negotiable=passed,
                    valuable=passed,
                    estimable=passed,
                    small=passed,
                    testable=failed,
                ),
                story_points=passed,
            )
        ],
        search_total=1,
    )


def _advice_batch() -> StoryAdviceBatch:
    return StoryAdviceBatch(
        stories=[
            StoryAdvice(
                issue_id="AD-1",
                source_overall_status="PASS",
                priority_actions=["Add explicit Given/When/Then acceptance criteria."],
                criteria=[
                    CriterionAdvice(
                        criterion=criterion,
                        source_status="PASS",
                        observation="V4 reported this criterion.",
                        recommendation="Preserve the current quality.",
                    )
                    for criterion in _CRITERIA
                ],
                suggested_description=(
                    "As a user, I can reset my password.\n"
                    "Given [confirm account state]\n"
                    "When [confirm request]\n"
                    "Then [confirm expected outcome]"
                ),
                questions_for_product_owner=["What is the reset link expiry?"],
                story_points_guidance="Retain the estimate unless scope changes.",
            )
        ]
    )


class AdviceSchemaTests(unittest.TestCase):
    def test_requires_exactly_one_entry_for_each_v4_criterion(self) -> None:
        data = _advice_batch().model_dump()
        data["stories"][0]["criteria"].pop()
        with self.assertRaises(ValidationError):
            StoryAdviceBatch.model_validate(data)

    def test_html_report_escapes_advice_and_description(self) -> None:
        batch = _advice_batch()
        batch.stories[0].suggested_description = "<script>alert(1)</script>"
        batch.stories[0].criteria[0].recommendation = "<b>unsafe</b>"

        rendered = render_advice_html(batch)

        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        self.assertIn("&lt;b&gt;unsafe&lt;/b&gt;", rendered)
        self.assertNotIn("<script>", rendered)


class AdviceCallbackTests(unittest.TestCase):
    def test_v5_exposes_an_a2a_agent_card(self) -> None:
        self.assertEqual(root_agent.name, "jira_advisor_v5")
        self.assertFalse(root_agent.tools)
        card_path = (
            Path(__file__).parents[1] / "main" / "jira_app_v5" / "agent.json"
        )
        card = _compat.parse_agent_card(json.loads(card_path.read_text()))
        self.assertEqual(card.name, "jira_advisor_v5")
        self.assertEqual(
            card.supported_interfaces[0].url,
            "http://127.0.0.1:8001/a2a/jira_app_v5",
        )

    def test_before_callback_validates_v4_review_json(self) -> None:
        class FakeContext:
            user_content = types.Content(
                role="user",
                parts=[types.Part(text=_source_batch().model_dump_json())],
            )
            state = {
                ADVICE_INPUT_KEY: "stale",
                ADVICE_OUTPUT_KEY: {"stale": True},
                ADVICE_INPUT_ERROR_KEY: "old error",
            }

        result = before_agent_callback(FakeContext())

        self.assertIsNone(result)
        self.assertEqual(
            StoryReviewBatch.model_validate_json(FakeContext.state[ADVICE_INPUT_KEY]),
            _source_batch(),
        )
        self.assertEqual(FakeContext.state[ADVICE_OUTPUT_KEY], "")
        self.assertEqual(FakeContext.state[ADVICE_INPUT_ERROR_KEY], "")

    def test_invalid_input_returns_prompt_without_after_callback_error(self) -> None:
        class FakeContext:
            user_content = types.Content(
                role="user",
                parts=[types.Part(text="Review AD-1")],
            )
            state = {}

        context = FakeContext()
        before_response = before_agent_callback(context)
        after_response = asyncio.run(after_agent_callback(context))

        self.assertIn("V5 expects the V4 review JSON", before_response.parts[0].text)
        self.assertEqual(after_response.parts[0].text, before_response.parts[0].text)

    def test_after_callback_preserves_v4_statuses_and_saves_report(self) -> None:
        dated_filename = (
            "2026-12-18T14-43-43-723029Z-AD-1-improvement-advice.html"
        )

        class FakeContext:
            session = SimpleNamespace(id="session-123")
            state = {
                ADVICE_INPUT_KEY: _source_batch().model_dump_json(),
                ADVICE_OUTPUT_KEY: _advice_batch().model_dump(),
            }

        context = FakeContext()
        with (
            patch(
                "main.jira_app_v5.agent.upload_html_report",
                new=AsyncMock(
                    return_value=(
                        f"reports/session-123/{dated_filename}",
                        dated_filename,
                    )
                ),
            ) as upload,
            patch("pathlib.Path.write_text") as local_write,
        ):
            response = asyncio.run(after_agent_callback(context))

        serialized_advice = json.loads(response.parts[1].text)
        report = upload.await_args.args[2]
        self.assertIn("V4 overall status:</strong>", report)
        self.assertIn(">FAILED</span>", report)
        self.assertEqual(
            serialized_advice["stories"][0]["source_overall_status"],
            "FAILED",
        )
        self.assertEqual(
            {
                item["criterion"]: item["source_status"]
                for item in serialized_advice["stories"][0]["criteria"]
            }["gherkin_format"],
            "FAILED",
        )
        upload.assert_awaited_once_with(
            "session-123",
            "AD-1-improvement-advice.html",
            report,
        )
        self.assertIn(
            f"gs://{GCS_BUCKET_NAME}/reports/session-123/{dated_filename}",
            response.parts[0].text,
        )
        local_write.assert_not_called()


if __name__ == "__main__":
    unittest.main()

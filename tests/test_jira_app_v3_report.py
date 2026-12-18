import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from main.jira_app_v3.agent import (
    STORY_REVIEW_ARTIFACT_KEY,
    STORY_REVIEW_OUTPUT_KEY,
    STORY_REVIEW_REQUEST_KEY,
    after_agent_callback,
    before_agent_callback,
)
from main.jira_app_v3.report import (
    CriterionResult,
    InvestAssessment,
    StoryReview,
    StoryReviewBatch,
    batch_report_filename,
    render_report_html,
    report_filename,
)


def _passing_review() -> StoryReview:
    passing = CriterionResult(status="PASS", evidence="Evidence supports the check.")
    return StoryReview(
        issue_id="AD-20",
        description="A <billing> user story & details.",
        valid_description=passing,
        gherkin_format=passing,
        invest=InvestAssessment(
            independent=passing,
            negotiable=passing,
            valuable=passing,
            estimable=passing,
            small=passing,
            testable=passing,
        ),
        story_points=passing,
    )


class ReportTests(unittest.TestCase):
    def test_computes_overall_status_from_four_criteria(self) -> None:
        review = _passing_review()
        self.assertEqual(review.overall_status, "PASS")
        review.story_points = CriterionResult(
            status="FAILED",
            evidence="The estimate is missing.",
        )
        self.assertEqual(review.overall_status, "FAILED")

    def test_report_escapes_jira_text_and_has_interactive_details(self) -> None:
        rendered = render_report_html(
            StoryReviewBatch(reviews=[_passing_review()], search_total=1)
        )
        self.assertIn("A &lt;billing&gt; user story &amp; details.", rendered)
        self.assertIn("<details>", rendered)
        self.assertIn("Independent", rendered)
        self.assertIn(".pass", rendered)
        self.assertIn(".failed", rendered)
        self.assertNotIn("<billing>", rendered)

    def test_batch_report_includes_all_stories_and_truncation_notice(self) -> None:
        first_review = _passing_review()
        second_review = first_review.model_copy(update={"issue_id": "AD-21"})
        batch = StoryReviewBatch(
            reviews=[first_review, second_review],
            search_total=3,
            missing_issue_keys=["AD-404"],
        )

        rendered = render_report_html(batch)

        self.assertIn("Stories in report:</strong> 2", rendered)
        self.assertIn("AD-20", rendered)
        self.assertIn("AD-21", rendered)
        self.assertIn("Jira matched 3 stories", rendered)
        self.assertIn("Requested issues not found: AD-404", rendered)
        self.assertEqual(batch_report_filename(batch), "jira-story-review-batch.html")

    def test_empty_report_does_not_claim_matches_were_reviewed(self) -> None:
        rendered = render_report_html(
            StoryReviewBatch(
                reviews=[],
                search_total=1,
                missing_issue_keys=["AD-1"],
            )
        )

        self.assertIn("Stories in report:</strong> 0", rendered)
        self.assertIn("No stories reviewed", rendered)
        self.assertIn("Requested issues not found: AD-1", rendered)
        self.assertNotIn("Jira matched 1 stories", rendered)
        self.assertNotIn("No matching Jira stories were found.", rendered)

    def test_filename_uses_only_valid_issue_keys(self) -> None:
        self.assertEqual(report_filename("ad-20"), "AD-20-story-review.html")
        self.assertEqual(report_filename("../../bad"), "jira-story-review.html")


class CallbackTests(unittest.TestCase):
    def test_callbacks_capture_request_and_save_downloadable_html(self) -> None:
        class FakeCallbackContext:
            def __init__(self) -> None:
                from google.genai import types

                self.user_content = types.Content(
                    role="user",
                    parts=[types.Part(text="Review AD-20")],
                )
                self.state = {
                    STORY_REVIEW_OUTPUT_KEY: "stale result",
                    STORY_REVIEW_ARTIFACT_KEY: "stale.html",
                }
                self.saved = None

            async def save_artifact(self, filename, artifact, custom_metadata=None):
                self.saved = (filename, artifact, custom_metadata)
                return 1

        context = FakeCallbackContext()
        before_agent_callback(context)
        self.assertEqual(context.state[STORY_REVIEW_REQUEST_KEY], "Review AD-20")
        self.assertEqual(context.state[STORY_REVIEW_OUTPUT_KEY], "")
        self.assertEqual(context.state[STORY_REVIEW_ARTIFACT_KEY], "")

        context.state[STORY_REVIEW_OUTPUT_KEY] = StoryReviewBatch(
            reviews=[_passing_review()],
            search_total=1,
        ).model_dump()
        with TemporaryDirectory() as tmp_dir:
            with patch("main.jira_app_v3.agent.REPORT_DIR", Path(tmp_dir)):
                response = asyncio.run(after_agent_callback(context))
            local_report = Path(tmp_dir) / "AD-20-story-review.html"
            self.assertIn("<!doctype html>", local_report.read_text(encoding="utf-8"))

        self.assertEqual(context.saved[0], "AD-20-story-review.html")
        self.assertEqual(context.saved[1].inline_data.mime_type, "text/html")
        self.assertIn(b"Jira User Story Review", context.saved[1].inline_data.data)
        self.assertIn("Interactive HTML report saved to", response.parts[0].text)


if __name__ == "__main__":
    unittest.main()

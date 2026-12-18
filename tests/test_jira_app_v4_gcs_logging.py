import asyncio
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import AsyncMock, patch

from google.api_core.exceptions import NotFound, PreconditionFailed
from google.genai import types
from pydantic import BaseModel

from main.jira_app_v3.report import CriterionResult, InvestAssessment, StoryReview
from main.jira_app_v4.agent import (
    STORY_REVIEW_ARTIFACT_KEY,
    STORY_REVIEW_OUTPUT_KEY,
    RETRIEVAL_METADATA_KEY,
    RETRIEVED_ISSUES_KEY,
    after_tool_callback,
    after_agent_callback,
    before_agent_callback,
    root_agent,
)
from main.jira_app_v4.gcs_logging import (
    _append_daily_jsonl_sync,
    _jsonable,
    log_event,
    redact_payload,
    report_object_name,
)
from main.jira_app_v3.report import StoryReviewBatch


def _sample_batch() -> StoryReviewBatch:
    passing = CriterionResult(status="PASS", evidence="Verified.")
    review = StoryReview(
        issue_id="AD-1",
        description="A test story.",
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
    return StoryReviewBatch(reviews=[review], search_total=1)


class GcsLogTests(unittest.TestCase):
    def test_serializes_pydantic_payloads_containing_model_classes(self) -> None:
        class ToolSchema(BaseModel):
            value: str

        class ModelRequest(BaseModel):
            response_schema: Any

        result = _jsonable(ModelRequest(response_schema=ToolSchema))
        self.assertEqual(
            result["response_schema"],
            f"{ToolSchema.__module__}.{ToolSchema.__qualname__}",
        )

    def test_redacts_sensitive_fields_and_inline_values(self) -> None:
        result = redact_payload(
            {
                "user_email": "jay@example.com",
                "api_token": "do-not-log",
                "message": "Contact jay@example.com; password=hunter2",
                "safe": "AD-123",
            }
        )
        self.assertEqual(result["user_email"], "[REDACTED]")
        self.assertEqual(result["api_token"], "[REDACTED]")
        self.assertNotIn("jay@example.com", result["message"])
        self.assertNotIn("hunter2", result["message"])
        self.assertEqual(result["safe"], "AD-123")

    def test_report_object_is_date_prefixed_and_session_scoped(self) -> None:
        object_name, filename = report_object_name(
            "session-123",
            "jira-story-review-batch.html",
            datetime(2026, 12, 18, 12, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(
            object_name,
            "reports/session-123/2026-12-18T12-30-00-000000Z-jira-story-review-batch.html",
        )
        self.assertTrue(filename.startswith("2026-12-18"))
        self.assertTrue(filename.endswith(".html"))

    def test_log_event_uses_session_date_path_and_redacts_content(self) -> None:
        class FakeContext:
            session = type("Session", (), {"id": "session-123"})()
            invocation_id = "invocation-1"
            agent_name = "jira_observer_v4"

        captured = {}

        def fake_append(object_name: str, line: bytes) -> None:
            captured["object_name"] = object_name
            captured["record"] = json.loads(line.decode("utf-8"))

        with patch(
            "main.jira_app_v4.gcs_logging._append_daily_jsonl_sync",
            side_effect=fake_append,
        ):
            asyncio.run(
                log_event(
                    FakeContext(),
                    "agent.before",
                    {"user_query": "Review AD-1 for jay@example.com"},
                )
            )

        self.assertRegex(captured["object_name"], r"^logs/session-123/\d{4}-\d{2}-\d{2}\.jsonl$")
        self.assertEqual(captured["record"]["event_type"], "agent.before")
        self.assertIsInstance(captured["record"]["timestamp"], int)
        self.assertEqual(
            captured["record"]["timestamp"],
            captured["record"]["timestamp_unix_microseconds"],
        )
        self.assertRegex(
            captured["record"]["timestamp_utc"],
            r"^\d{4}-\d{2}-\d{2}T.*\.\d{6}Z$",
        )
        self.assertNotIn("jay@example.com", json.dumps(captured["record"]))

    def test_daily_jsonl_appends_with_generation_checked_rewrites(self) -> None:
        class FakeBlob:
            def __init__(self, store, name):
                self.store = store
                self.name = name
                self.generation = None

            def reload(self):
                if self.name not in self.store:
                    raise NotFound("missing")
                self.generation = self.store[self.name][0]

            def download_as_bytes(self, if_generation_match):
                generation, content = self.store[self.name]
                if generation != if_generation_match:
                    raise PreconditionFailed("changed")
                return content

            def upload_from_string(
                self,
                content,
                content_type,
                if_generation_match,
            ):
                existing = self.store.get(self.name)
                current_generation = existing[0] if existing else 0
                if current_generation != if_generation_match:
                    raise PreconditionFailed("changed")
                self.store[self.name] = (current_generation + 1, content)

        class FakeBucket:
            def __init__(self):
                self.store = {}

            def blob(self, name):
                return FakeBlob(self.store, name)

        class FakeClient:
            def __init__(self):
                self.fake_bucket = FakeBucket()

            def bucket(self, name):
                return self.fake_bucket

        client = FakeClient()
        with patch(
            "main.jira_app_v4.gcs_logging._storage_client",
            return_value=client,
        ):
            _append_daily_jsonl_sync("logs/session/2026-12-18.jsonl", b'{"a":1}\n')
            _append_daily_jsonl_sync("logs/session/2026-12-18.jsonl", b'{"b":2}\n')

        self.assertEqual(
            client.fake_bucket.store["logs/session/2026-12-18.jsonl"][1],
            b'{"a":1}\n{"b":2}\n',
        )


class CallbackTests(unittest.TestCase):
    def test_agent_has_all_event_logging_callbacks(self) -> None:
        self.assertIsNotNone(root_agent.before_agent_callback)
        self.assertIsNotNone(root_agent.after_agent_callback)
        self.assertIsNotNone(root_agent.before_model_callback)
        self.assertIsNotNone(root_agent.after_model_callback)
        self.assertIsNotNone(root_agent.before_tool_callback)
        self.assertIsNotNone(root_agent.after_tool_callback)

    def test_before_agent_callback_logs_user_query_and_clears_previous_result(self) -> None:
        class FakeContext:
            user_content = types.Content(
                role="user",
                parts=[types.Part(text="Review AD-1")],
            )
            state = {
                STORY_REVIEW_OUTPUT_KEY: {"stale": True},
                STORY_REVIEW_ARTIFACT_KEY: "stale.html",
                RETRIEVED_ISSUES_KEY: [{"key": "AD-2"}],
                RETRIEVAL_METADATA_KEY: {"total": 1},
            }

        with patch(
            "main.jira_app_v4.agent.log_event",
            new=AsyncMock(),
        ) as log:
            asyncio.run(before_agent_callback(FakeContext()))

        context = FakeContext()
        self.assertEqual(context.state[STORY_REVIEW_OUTPUT_KEY], "")
        self.assertEqual(context.state[STORY_REVIEW_ARTIFACT_KEY], "")
        self.assertEqual(context.state[RETRIEVED_ISSUES_KEY], [])
        self.assertIsNone(context.state[RETRIEVAL_METADATA_KEY])
        log.assert_awaited_once()

    def test_after_tool_callback_captures_authoritative_jira_results(self) -> None:
        class FakeContext:
            def __init__(self) -> None:
                self.state = {
                    RETRIEVED_ISSUES_KEY: [],
                    RETRIEVAL_METADATA_KEY: None,
                }

        with patch("main.jira_app_v4.agent.log_event", new=AsyncMock()):
            context = FakeContext()
            asyncio.run(
                after_tool_callback(
                    type("Tool", (), {"name": "mcp__jira_get_issues"})(),
                    {"issue_keys": ["AD-01"]},
                    context,
                    {
                        "issues": [{"key": "AD-1", "description": "Story"}],
                        "total": 1,
                        "missing_issue_keys": [],
                    },
                )
            )

        self.assertEqual(
            context.state[RETRIEVED_ISSUES_KEY],
            [{"key": "AD-1", "description": "Story"}],
        )
        self.assertEqual(
            context.state[RETRIEVAL_METADATA_KEY],
            {"total": 1, "missing_issue_keys": []},
        )

    def test_after_tool_callback_unwraps_mcp_text_content(self) -> None:
        class FakeContext:
            state = {
                RETRIEVED_ISSUES_KEY: [],
                RETRIEVAL_METADATA_KEY: None,
            }

        with patch("main.jira_app_v4.agent.log_event", new=AsyncMock()):
            asyncio.run(
                after_tool_callback(
                    type("Tool", (), {"name": "jira_get_issue"})(),
                    {},
                    FakeContext(),
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"key": "AD-1", "description": "Story"}
                                ),
                            }
                        ],
                        "isError": False,
                    },
                )
            )

        context = FakeContext()
        self.assertEqual(
            context.state[RETRIEVED_ISSUES_KEY],
            [{"key": "AD-1", "description": "Story"}],
        )
        self.assertEqual(
            context.state[RETRIEVAL_METADATA_KEY],
            {"total": 1, "missing_issue_keys": []},
        )

    def test_after_agent_saves_session_scoped_local_and_gcs_reports(self) -> None:
        model_batch = _sample_batch()
        model_batch.reviews[0] = model_batch.reviews[0].model_copy(
            update={"issue_id": "AD-01"}
        )
        model_batch.search_total = 99

        class FakeContext:
            session = type("Session", (), {"id": "session-123"})()
            state = {
                STORY_REVIEW_OUTPUT_KEY: model_batch.model_dump(),
                RETRIEVED_ISSUES_KEY: [{"key": "AD-1"}],
                RETRIEVAL_METADATA_KEY: {
                    "total": 1,
                    "missing_issue_keys": [],
                },
            }

            async def save_artifact(self, filename, artifact, custom_metadata=None):
                self.artifact = (filename, artifact, custom_metadata)
                return 1

        with (
            TemporaryDirectory() as tmp_dir,
            patch("main.jira_app_v4.agent.REPORT_DIR", Path(tmp_dir)),
            patch(
                "main.jira_app_v4.agent.upload_html_report",
                new=AsyncMock(
                    return_value=(
                        "reports/session-123/2026-12-18T12-00-00Z-AD-1-story-review.html",
                        "2026-12-18T12-00-00Z-AD-1-story-review.html",
                    )
                ),
            ) as upload,
            patch("main.jira_app_v4.agent.log_event", new=AsyncMock()) as log,
        ):
            context = FakeContext()
            response = asyncio.run(after_agent_callback(context))
            serialized_review = json.loads(response.parts[1].text)
            local_report = (
                Path(tmp_dir)
                / "session-123"
                / "2026-12-18T12-00-00Z-AD-1-story-review.html"
            )
            self.assertTrue(local_report.exists())
            self.assertIn("AD-1", local_report.read_text(encoding="utf-8"))
            self.assertNotIn("AD-01", local_report.read_text(encoding="utf-8"))
            self.assertEqual(context.artifact[1].inline_data.mime_type, "text/html")
            self.assertEqual(
                context.state[STORY_REVIEW_ARTIFACT_KEY],
                "session-123/2026-12-18T12-00-00Z-AD-1-story-review.html",
            )
            self.assertIn(
                "gs://adk_demo_1912/reports/session-123/",
                response.parts[0].text,
            )
            upload.assert_awaited_once()
            self.assertEqual(log.await_count, 2)
            self.assertEqual(log.await_args_list[-1].args[1], "agent.after")
            self.assertEqual(
                log.await_args_list[-1].args[2]["response"],
                response.parts[0].text,
            )
            self.assertEqual(log.await_args_list[-1].args[2]["search_total"], 1)
            self.assertEqual(
                log.await_args_list[-1].args[2]["report"]["issue_ids"],
                ["AD-1"],
            )
            self.assertEqual(
                [review["issue_id"] for review in serialized_review["reviews"]],
                ["AD-1"],
            )
            self.assertEqual(serialized_review["search_total"], 1)


if __name__ == "__main__":
    unittest.main()

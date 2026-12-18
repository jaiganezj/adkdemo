import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch

os.environ.update(
    {
        "JIRA_BASE_URL": "https://example.atlassian.net",
        "JIRA_ACCOUNT_EMAIL": "test@example.com",
        "JIRA_API_TOKEN": "test-token",
        "JIRA_PROJECT_KEY": "AD",
    }
)

from jira_mcp_server.server import (  # noqa: E402
    _description_to_text,
    _canonical_issue_key,
    _issue_review_data,
    _normalize_issue_keys,
    _plain_text_to_adf,
    _update_jira_description,
    _validate_update_approval,
    jira_get_issues,
    jira_update_issue,
)
from jira_mcp_server.approval import description_change_sha256  # noqa: E402


class IssueKeyValidationTests(unittest.TestCase):
    def test_normalizes_and_deduplicates_project_issue_keys(self) -> None:
        self.assertEqual(
            _normalize_issue_keys([" ad-1 ", "AD-2", "AD-1"]),
            ["AD-1", "AD-2"],
        )

    def test_removes_leading_zeroes_from_issue_keys(self) -> None:
        self.assertEqual(_canonical_issue_key("AD-01"), "AD-1")

    def test_rejects_issue_keys_outside_configured_project(self) -> None:
        with self.assertRaises(ValueError):
            _normalize_issue_keys(["OTHER-1"])

    def test_rejects_more_than_server_batch_limit(self) -> None:
        with self.assertRaises(ValueError):
            _normalize_issue_keys([f"AD-{index}" for index in range(51)])

    def test_issue_serializer_includes_description_and_story_points(self) -> None:
        issue = {
            "key": "AD-1",
            "fields": {
                "summary": "Example",
                "description": "As a user, I can...",
                "customfield_10016": 5,
            },
        }
        result = _issue_review_data(issue, "customfield_10016")
        self.assertEqual(result["description"], "As a user, I can...")
        self.assertEqual(result["story_points"], 5)

    def test_issue_serializer_flattens_jira_adf_description(self) -> None:
        issue = {
            "key": "AD-1",
            "fields": {
                "description": {
                    "type": "doc",
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [{"type": "text", "text": "First line"}],
                        },
                        {
                            "type": "paragraph",
                            "content": [{"type": "text", "text": "Second line"}],
                        },
                    ],
                }
            },
        }

        self.assertEqual(
            _issue_review_data(issue, None)["description"],
            "First line\nSecond line",
        )

    def test_plain_text_description_converts_to_jira_adf(self) -> None:
        self.assertEqual(
            _plain_text_to_adf("First line\n\nSecond line"),
            {
                "type": "doc",
                "version": 1,
                "content": [
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": "First line"}],
                    },
                    {"type": "paragraph", "content": []},
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": "Second line"}],
                    },
                ],
            },
        )

    def test_update_tool_rejects_mismatched_approval_hash(self) -> None:
        with self.assertRaisesRegex(ValueError, "proposal_sha256"):
            _validate_update_approval(
                "AD-1",
                "old",
                "new",
                "000000000000",
                "0" * 64,
            )

    def test_update_tool_checks_current_description_before_put(self) -> None:
        class FakeResponse:
            is_error = False
            status_code = 200
            text = ""

            def json(self):
                return {
                    "fields": {
                        "description": {
                            "type": "doc",
                            "content": [
                                {
                                    "type": "paragraph",
                                    "content": [
                                        {"type": "text", "text": "changed elsewhere"}
                                    ],
                                }
                            ],
                        }
                    }
                }

        class FakeClient:
            put_called = False

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def get(self, *args, **kwargs):
                return FakeResponse()

            async def put(self, *args, **kwargs):
                self.put_called = True
                return FakeResponse()

        async def run_test() -> None:
            fake_client = FakeClient()
            with patch(
                "jira_mcp_server.server.httpx.AsyncClient",
                return_value=fake_client,
            ):
                with self.assertRaisesRegex(RuntimeError, "changed after approval"):
                    await _update_jira_description(
                        "AD-1",
                        "original",
                        "approved replacement",
                        "ABCDEF123456",
                    )
            self.assertFalse(fake_client.put_called)

        asyncio.run(run_test())

    def test_update_tool_validates_code_and_calls_scoped_update(self) -> None:
        async def run_test() -> None:
            expected = "original"
            replacement = "approved replacement"
            digest = description_change_sha256("AD-1", expected, replacement)
            with patch(
                "jira_mcp_server.server._update_jira_description",
                new=AsyncMock(
                    return_value={
                        "issue_key": "AD-1",
                        "updated": True,
                        "approval_id": digest[:12].upper(),
                        "description_sha256": digest,
                    }
                ),
            ) as update:
                result = await jira_update_issue(
                    "ad-01",
                    expected,
                    replacement,
                    digest[:12].upper(),
                    digest,
                )
            self.assertTrue(result["updated"])
            update.assert_awaited_once_with(
                "AD-1",
                expected,
                replacement,
                digest[:12].upper(),
            )

        asyncio.run(run_test())


class BulkGetTests(unittest.TestCase):
    def test_multiple_issues_use_one_jira_search_request(self) -> None:
        async def run_test() -> None:
            issues = [
                {"key": "AD-1", "fields": {"summary": "One"}},
                {"key": "AD-2", "fields": {"summary": "Two"}},
            ]
            with (
                patch(
                    "jira_mcp_server.server._story_points_field_id",
                    new=AsyncMock(return_value="customfield_10016"),
                ),
                patch(
                    "jira_mcp_server.server._jira_get",
                    new=AsyncMock(return_value={"issues": issues, "total": 2}),
                ) as jira_get,
            ):
                result = await jira_get_issues(["AD-2", "AD-1"])

            self.assertEqual(jira_get.await_count, 1)
            path, params = jira_get.await_args.args
            self.assertEqual(path, "/rest/api/3/search/jql")
            self.assertIn("key in (AD-2, AD-1)", params["jql"])
            self.assertIn("description", params["fields"])
            self.assertIn("customfield_10016", params["fields"])
            self.assertEqual(
                [issue["key"] for issue in result["issues"]],
                ["AD-2", "AD-1"],
            )

        asyncio.run(run_test())


if __name__ == "__main__":
    unittest.main()

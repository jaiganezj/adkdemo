import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest

from main.jira_app_v7.agent import (
    after_agent_callback,
    after_tool_callback,
    before_tool_callback,
    root_agent,
)
from main.jira_app_v7.execution import (
    APPROVED_PROPOSAL_STATE_KEY,
    EXECUTION_RESULT_STATE_KEY,
    JiraDescriptionProposal,
    approval_code,
    canonical_issue_key,
    create_proposal,
    description_change_sha256,
)
from jira_mcp_server.approval import (
    approval_code as mcp_approval_code,
    canonical_issue_key as mcp_canonical_issue_key,
    description_change_sha256 as mcp_description_change_sha256,
)


def _approved_proposal() -> JiraDescriptionProposal:
    proposal = create_proposal("AD-1", "original", "approved replacement", "AD")
    approved = proposal.model_copy(
        update={"approved_at": datetime.now(timezone.utc)}
    )
    approved.ensure_approved()
    return approved


class ExecutorGateTests(unittest.TestCase):
    def test_v7_and_mcp_share_the_approval_payload_contract(self) -> None:
        issue_key = "AD-1"
        expected = "original"
        replacement = "approved replacement"

        self.assertEqual(
            canonical_issue_key(issue_key, "AD"),
            mcp_canonical_issue_key(issue_key, "AD"),
        )
        digest = description_change_sha256(issue_key, expected, replacement)
        self.assertEqual(
            digest,
            mcp_description_change_sha256(issue_key, expected, replacement),
        )
        self.assertEqual(approval_code(digest), mcp_approval_code(digest))

    def test_executor_is_named_and_requires_only_mcp_updates(self) -> None:
        self.assertEqual(root_agent.name, "jira_executor_v7")
        self.assertEqual(len(root_agent.tools), 1)

    def test_exact_approved_mcp_arguments_are_allowed(self) -> None:
        proposal = _approved_proposal()
        context = SimpleNamespace(
            state={APPROVED_PROPOSAL_STATE_KEY: proposal.model_dump_json()}
        )
        tool = SimpleNamespace(name="jira_update_issue")
        args = {
            "issue_key": proposal.issue_key,
            "expected_description": proposal.expected_description,
            "new_description": proposal.new_description,
            "approval_id": proposal.approval_id,
            "proposal_sha256": proposal.proposal_sha256,
        }

        asyncio.run(before_tool_callback(tool, args, context))

    def test_executor_replaces_model_arguments_with_approved_payload(self) -> None:
        proposal = _approved_proposal()
        context = SimpleNamespace(
            state={APPROVED_PROPOSAL_STATE_KEY: proposal.model_dump_json()}
        )
        tool = SimpleNamespace(name="jira_update_issue")
        args = {
            "issue_key": proposal.issue_key,
            "expected_description": proposal.expected_description,
            "new_description": "model altered this",
            "approval_id": proposal.approval_id,
            "proposal_sha256": proposal.proposal_sha256,
        }

        asyncio.run(before_tool_callback(tool, args, context))

        self.assertEqual(
            args,
            {
                "issue_key": proposal.issue_key,
                "expected_description": proposal.expected_description,
                "new_description": proposal.new_description,
                "approval_id": proposal.approval_id,
                "proposal_sha256": proposal.proposal_sha256,
            },
        )

    def test_executor_requires_a_confirmed_mcp_result(self) -> None:
        proposal = _approved_proposal()
        context = SimpleNamespace(
            state={APPROVED_PROPOSAL_STATE_KEY: proposal.model_dump_json()}
        )
        tool = SimpleNamespace(name="jira_update_issue")

        asyncio.run(
            after_tool_callback(
                tool,
                {},
                context,
                {"structuredContent": {"issue_key": "AD-1", "updated": True}},
            )
        )
        self.assertTrue(context.state[EXECUTION_RESULT_STATE_KEY])

        response = asyncio.run(after_agent_callback(context))
        self.assertIn("Updated the description for AD-1", response.parts[0].text)

    def test_executor_rejects_mcp_error_response(self) -> None:
        proposal = _approved_proposal()
        context = SimpleNamespace(
            state={APPROVED_PROPOSAL_STATE_KEY: proposal.model_dump_json()}
        )
        tool = SimpleNamespace(name="jira_update_issue")

        with self.assertRaisesRegex(RuntimeError, "did not confirm"):
            asyncio.run(
                after_tool_callback(
                    tool,
                    {},
                    context,
                    {"isError": True, "content": [{"text": "permission denied"}]},
                )
            )


if __name__ == "__main__":
    unittest.main()

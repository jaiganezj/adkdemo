import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

from main.jira_app_v3.report import (
    CriterionResult,
    InvestAssessment,
    StoryReview,
    StoryReviewBatch,
)
from main.jira_app_v4.agent import root_agent as v4_root_agent
from main.jira_app_v5.advice import (
    CriterionAdvice,
    StoryAdvice,
    StoryAdviceBatch,
)
from main.jira_app_v6.agent import (
    V5_AGENT_CARD_URL,
    V6_ADVICE_BATCH_KEY,
    V6_CANDIDATE_ISSUES_KEY,
    V6_EXECUTION_RESULT_KEY,
    V6_REVIEW_BATCH_KEY,
    V6_USER_REQUEST_KEY,
    V6_V4_REPORT_KEY,
    _after_v4_agent_callback,
    _build_v5_request_parts,
    _v4_orchestrator_agent,
    _v5_remote_agent,
    after_tool_callback,
    before_agent_callback,
    before_tool_callback,
    _parse_advice_batch,
    orchestrator_after_agent_callback,
    root_agent,
)
from main.jira_app_v7.agent import before_agent_callback as v7_before_agent_callback
from main.jira_app_v7.execution import (
    APPROVED_PROPOSAL_STATE_KEY,
    FLOW_ACTION_STATE_KEY,
    PENDING_PROPOSAL_STATE_KEY,
    JiraDescriptionProposal,
    create_proposal,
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


def _review_batch() -> StoryReviewBatch:
    passed = CriterionResult(status="PASS", evidence="The criterion passed.")
    return StoryReviewBatch(
        reviews=[
            StoryReview(
                issue_id="AD-1",
                description="As a user, I can reset my password.",
                valid_description=passed,
                gherkin_format=passed,
                invest=InvestAssessment(
                    independent=passed,
                    negotiable=passed,
                    valuable=passed,
                    estimable=passed,
                    small=passed,
                    testable=passed,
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
                priority_actions=["Clarify the expected result."],
                criteria=[
                    CriterionAdvice(
                        criterion=criterion,
                        source_status="PASS",
                        observation="The criterion passed.",
                        recommendation="Keep the current behavior.",
                    )
                    for criterion in _CRITERIA
                ],
                suggested_description=(
                    "As a user, I can reset my password.\n"
                    "Given an active account\n"
                    "When I request a reset\n"
                    "Then I receive a single-use link"
                ),
                story_points_guidance="Keep the estimate.",
            )
        ]
    )


class OrchestratorCompositionTests(unittest.TestCase):
    def test_observer_advisor_approval_and_executor_are_visible_tools(self) -> None:
        tools = {tool.name: tool for tool in root_agent.tools}

        self.assertEqual(root_agent.name, "jira_orchestrator_v6")
        self.assertEqual(
            set(tools),
            {
                "jira_observer_v4",
                "jira_advisor_v5",
                "jira_executor_v7",
            },
        )
        self.assertTrue(
            all(
                isinstance(tools[name], AgentTool)
                for name in (
                    "jira_observer_v4",
                    "jira_advisor_v5",
                    "jira_executor_v7",
                )
            )
        )
        self.assertFalse(tools["jira_observer_v4"].skip_summarization)
        self.assertFalse(tools["jira_advisor_v5"].skip_summarization)
        self.assertFalse(tools["jira_executor_v7"].skip_summarization)
        self.assertIs(tools["jira_observer_v4"].agent, _v4_orchestrator_agent)
        self.assertIsInstance(tools["jira_advisor_v5"].agent, RemoteA2aAgent)
        self.assertEqual(_v5_remote_agent._agent_card_source, V5_AGENT_CARD_URL)
        self.assertIs(
            _v5_remote_agent._context_builder,
            _build_v5_request_parts,
        )
        self.assertIsNot(_v4_orchestrator_agent, v4_root_agent)
        self.assertEqual(_v4_orchestrator_agent.name, "jira_observer_v4")

    def test_before_callback_clears_old_handoff_on_normal_request(self) -> None:
        class FakeContext:
            user_content = types.Content(
                role="user",
                parts=[types.Part(text="Review and advise Jira issue AD-1.")],
            )
            state = {
                V6_REVIEW_BATCH_KEY: "stale review",
                V6_V4_REPORT_KEY: "stale report",
            }

        self.assertIsNone(before_agent_callback(FakeContext()))
        self.assertEqual(FakeContext.state[V6_REVIEW_BATCH_KEY], "")
        self.assertEqual(FakeContext.state[V6_V4_REPORT_KEY], "")
        self.assertEqual(FakeContext.state[FLOW_ACTION_STATE_KEY], "normal")

    def test_v4_adapter_returns_only_validated_batch_json(self) -> None:
        batch = _review_batch()
        v4_response = types.Content(
            role="model",
            parts=[
                types.Part(text="V4 report saved at gs://bucket/report.html"),
                types.Part(text=batch.model_dump_json(indent=2)),
            ],
        )
        context = SimpleNamespace(state={})
        callback = AsyncMock(return_value=v4_response)

        with patch(
            "main.jira_app_v6.agent.v4_after_agent_callback",
            new=callback,
        ):
            result = asyncio.run(_after_v4_agent_callback(context))

        self.assertEqual(len(result.parts), 1)
        self.assertEqual(
            StoryReviewBatch.model_validate_json(result.parts[0].text),
            batch,
        )
        self.assertEqual(
            StoryReviewBatch.model_validate_json(
                context.state[V6_REVIEW_BATCH_KEY]
            ),
            batch,
        )

    def test_v5_context_builder_sends_exact_v4_json(self) -> None:
        batch = _review_batch()
        converted_part = object()
        converted_inputs = []

        def convert_part(part):
            converted_inputs.append(part)
            return [converted_part]

        invocation_context = SimpleNamespace(
            session=SimpleNamespace(
                state={V6_REVIEW_BATCH_KEY: batch.model_dump_json()}
            )
        )
        parts, context_id = _build_v5_request_parts(
            invocation_context,
            "jira_advisor_v5",
            convert_part,
        )

        self.assertEqual(converted_inputs[0].text, batch.model_dump_json())
        self.assertEqual(parts, [converted_part])
        self.assertIsNone(context_id)

    def test_advisor_callback_automatically_stages_single_proposal(self) -> None:
        context = SimpleNamespace(
            state={
                V6_REVIEW_BATCH_KEY: _review_batch().model_dump_json(),
                V6_USER_REQUEST_KEY: "Review and advise issue AD-1.",
                FLOW_ACTION_STATE_KEY: "normal",
            }
        )

        asyncio.run(
            after_tool_callback(
                SimpleNamespace(name="jira_advisor_v5"),
                {},
                context,
                _advice_batch().model_dump_json(),
            )
        )
        proposal = JiraDescriptionProposal.model_validate_json(
            context.state[PENDING_PROPOSAL_STATE_KEY]
        )

        self.assertEqual(proposal.issue_key, "AD-1")
        self.assertEqual(
            proposal.expected_description,
            _review_batch().reviews[0].description,
        )
        self.assertEqual(
            proposal.new_description,
            _advice_batch().stories[0].suggested_description,
        )
        self.assertEqual(context.state[FLOW_ACTION_STATE_KEY], "awaiting_approval")
        self.assertEqual(
            StoryAdviceBatch.model_validate_json(
                context.state[V6_ADVICE_BATCH_KEY]
            ),
            _advice_batch(),
        )
        self.assertIsNone(proposal.approved_at)

    def test_advisor_callback_requests_issue_selection_for_multiple_proposals(self) -> None:
        review_batch = _review_batch()
        second_review = review_batch.reviews[0].model_copy(
            update={
                "issue_id": "AD-2",
                "description": "As a user, I can update my email.",
            }
        )
        review_batch = StoryReviewBatch(
            reviews=[*review_batch.reviews, second_review],
            search_total=2,
        )
        advice_batch = _advice_batch()
        second_advice = advice_batch.stories[0].model_copy(
            update={
                "issue_id": "AD-2",
                "suggested_description": "As a user, I can update my email address.",
            }
        )
        advice_batch = StoryAdviceBatch(
            stories=[*advice_batch.stories, second_advice]
        )
        context = SimpleNamespace(
            state={
                V6_REVIEW_BATCH_KEY: review_batch.model_dump_json(),
                V6_USER_REQUEST_KEY: "Review and advise these stories.",
                FLOW_ACTION_STATE_KEY: "normal",
            }
        )

        asyncio.run(
            after_tool_callback(
                SimpleNamespace(name="jira_advisor_v5"),
                {},
                context,
                advice_batch.model_dump_json(),
            )
        )

        self.assertEqual(context.state[FLOW_ACTION_STATE_KEY], "approval_choice")
        self.assertEqual(
            json.loads(context.state[V6_CANDIDATE_ISSUES_KEY]),
            ["AD-1", "AD-2"],
        )

    def test_issue_selection_stages_the_selected_proposal(self) -> None:
        proposal = create_proposal("AD-2", "old", "new", "AD")
        advice_batch = _advice_batch()
        advice_batch = StoryAdviceBatch(
            stories=[
                *advice_batch.stories,
                advice_batch.stories[0].model_copy(
                    update={"issue_id": "AD-2", "suggested_description": "new"}
                ),
            ]
        )
        review_batch = _review_batch()
        review_batch = StoryReviewBatch(
            reviews=[
                *review_batch.reviews,
                review_batch.reviews[0].model_copy(
                    update={"issue_id": "AD-2", "description": "old"}
                ),
            ],
            search_total=2,
        )

        class FakeContext:
            user_content = types.Content(
                role="user",
                parts=[types.Part(text="AD-2")],
            )
            state = {
                V6_REVIEW_BATCH_KEY: review_batch.model_dump_json(),
                V6_ADVICE_BATCH_KEY: advice_batch.model_dump_json(),
                V6_CANDIDATE_ISSUES_KEY: '["AD-1","AD-2"]',
                FLOW_ACTION_STATE_KEY: "approval_choice",
            }

        before_agent_callback(FakeContext())
        staged = JiraDescriptionProposal.model_validate_json(
            FakeContext.state[PENDING_PROPOSAL_STATE_KEY]
        )
        self.assertEqual(staged.issue_key, proposal.issue_key)
        self.assertEqual(staged.new_description, proposal.new_description)
        self.assertEqual(FakeContext.state[FLOW_ACTION_STATE_KEY], "awaiting_approval")
        self.assertEqual(FakeContext.state[V6_CANDIDATE_ISSUES_KEY], "")

    def test_orchestrator_displays_exact_pending_proposal_to_human(self) -> None:
        proposal = create_proposal("AD-1", "original", "approved replacement", "AD")
        context = SimpleNamespace(
            state={
                FLOW_ACTION_STATE_KEY: "normal",
                PENDING_PROPOSAL_STATE_KEY: proposal.model_dump_json(),
            }
        )

        response = orchestrator_after_agent_callback(context)

        self.assertIn(f"APPROVE {proposal.approval_id}", response.parts[0].text)
        self.assertIn("Current description:\noriginal", response.parts[0].text)
        self.assertIn(
            "Proposed description:\napproved replacement",
            response.parts[0].text,
        )

    def test_advisor_batch_parser_extracts_json_from_report_response(self) -> None:
        response_text = (
            "V5 advice report saved to gs://bucket/report.html.\n"
            + _advice_batch().model_dump_json()
        )
        self.assertEqual(_parse_advice_batch(response_text), _advice_batch())

    def test_approval_callback_requires_exact_code_and_marks_proposal(self) -> None:
        proposal = create_proposal(
            "AD-1",
            "old description",
            "new description",
            "AD",
        )

        class FakeContext:
            user_content = types.Content(
                role="user",
                parts=[types.Part(text=f"APPROVE {proposal.approval_id}")],
            )
            state = {PENDING_PROPOSAL_STATE_KEY: proposal.model_dump_json()}

        self.assertIsNone(before_agent_callback(FakeContext()))
        approved = JiraDescriptionProposal.model_validate_json(
            FakeContext.state[APPROVED_PROPOSAL_STATE_KEY]
        )
        approved.ensure_approved()
        self.assertEqual(FakeContext.state[FLOW_ACTION_STATE_KEY], "approved")

    def test_unmatched_code_never_sets_executor_approval(self) -> None:
        proposal = create_proposal("AD-1", "old", "new", "AD")

        class FakeContext:
            user_content = types.Content(
                role="user",
                parts=[types.Part(text="GO AHEAD 000000000000")],
            )
            state = {
                PENDING_PROPOSAL_STATE_KEY: proposal.model_dump_json(),
                APPROVED_PROPOSAL_STATE_KEY: "stale approval",
            }

        self.assertIsNone(before_agent_callback(FakeContext()))
        self.assertEqual(
            FakeContext.state[APPROVED_PROPOSAL_STATE_KEY],
            "",
        )
        self.assertEqual(
            FakeContext.state[FLOW_ACTION_STATE_KEY],
            "approval_mismatch",
        )

    def test_rejection_clears_pending_proposal_without_approval(self) -> None:
        proposal = create_proposal("AD-1", "old", "new", "AD")

        class FakeContext:
            user_content = types.Content(
                role="user",
                parts=[types.Part(text=f"NO GO {proposal.approval_id}")],
            )
            state = {PENDING_PROPOSAL_STATE_KEY: proposal.model_dump_json()}

        self.assertIsNone(before_agent_callback(FakeContext()))
        self.assertEqual(FakeContext.state[PENDING_PROPOSAL_STATE_KEY], "")
        self.assertEqual(FakeContext.state[FLOW_ACTION_STATE_KEY], "rejected")

    def test_executor_rejects_direct_unapproved_invocation(self) -> None:
        class FakeContext:
            state = {}

        with self.assertRaisesRegex(RuntimeError, "requires an approved V6"):
            v7_before_agent_callback(FakeContext())

    def test_orchestrator_tool_gate_blocks_executor_without_approval(self) -> None:
        class FakeContext:
            state = {FLOW_ACTION_STATE_KEY: "normal"}

        response = before_tool_callback(
            SimpleNamespace(name="jira_executor_v7"),
            {},
            FakeContext(),
        )
        self.assertIn("only after", response["error"])

    def test_extra_advisor_call_after_staging_returns_block_without_error(self) -> None:
        proposal = create_proposal("AD-1", "old", "new", "AD")

        class FakeContext:
            state = {
                FLOW_ACTION_STATE_KEY: "awaiting_approval",
                PENDING_PROPOSAL_STATE_KEY: proposal.model_dump_json(),
            }

        response = before_tool_callback(
            SimpleNamespace(name="jira_advisor_v5"),
            {},
            FakeContext(),
        )

        self.assertIn("awaiting_approval", response["error"])
        asyncio.run(
            after_tool_callback(
                SimpleNamespace(name="jira_advisor_v5"),
                {},
                FakeContext(),
                response,
            )
        )
        proposal_response = orchestrator_after_agent_callback(FakeContext())
        self.assertIn(
            f"APPROVE {proposal.approval_id}",
            proposal_response.parts[0].text,
        )

    def test_executor_callback_accepts_agent_tool_text_confirmation(self) -> None:
        proposal = create_proposal("AD-1", "old", "new", "AD").model_copy(
            update={"approved_at": datetime.now(timezone.utc)}
        )
        context = SimpleNamespace(
            state={
                APPROVED_PROPOSAL_STATE_KEY: proposal.model_dump_json(),
                PENDING_PROPOSAL_STATE_KEY: proposal.model_dump_json(),
                FLOW_ACTION_STATE_KEY: "approved",
            }
        )

        asyncio.run(
            after_tool_callback(
                SimpleNamespace(name="jira_executor_v7"),
                {},
                context,
                (
                    f"Updated the description for {proposal.issue_key} in Jira. "
                    f"Approval ID: {proposal.approval_id}."
                ),
            )
        )

        self.assertEqual(context.state[FLOW_ACTION_STATE_KEY], "executed")
        self.assertTrue(context.state[V6_EXECUTION_RESULT_KEY])
        self.assertEqual(context.state[PENDING_PROPOSAL_STATE_KEY], "")

    def test_executor_callback_does_not_accept_error_text_as_success(self) -> None:
        proposal = create_proposal("AD-1", "old", "new", "AD").model_copy(
            update={"approved_at": datetime.now(timezone.utc)}
        )
        context = SimpleNamespace(
            state={
                APPROVED_PROPOSAL_STATE_KEY: proposal.model_dump_json(),
                FLOW_ACTION_STATE_KEY: "approved",
            }
        )

        asyncio.run(
            after_tool_callback(
                SimpleNamespace(name="jira_executor_v7"),
                {},
                context,
                "Error: jira permissions denied",
            )
        )

        self.assertEqual(context.state[FLOW_ACTION_STATE_KEY], "approved")
        self.assertEqual(context.state.get(V6_EXECUTION_RESULT_KEY), None)


if __name__ == "__main__":
    unittest.main()

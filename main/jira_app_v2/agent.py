"""ADK Jira agent that reads its instructions from context.md."""

from pathlib import Path

from google.adk.agents import Agent
from google.adk.tools.mcp_tool.mcp_session_manager import (
    StreamableHTTPConnectionParams,
)
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset

_CONTEXT_PATH = Path(__file__).with_name("context.md")
_INSTRUCTION = _CONTEXT_PATH.read_text(encoding="utf-8").strip()
if not _INSTRUCTION:
    raise RuntimeError(f"Agent context file is empty: {_CONTEXT_PATH}")

root_agent = Agent(
    name="jira_agent_v2",
    model="gemini-3.5-flash-lite",
    description="Read Jira issues from project AD using context stored in Markdown.",
    instruction=_INSTRUCTION,
    tools=[
        McpToolset(
            connection_params=StreamableHTTPConnectionParams(
                url="http://127.0.0.1:8765/mcp",
            ),
            tool_filter=["jira_search", "jira_get_issue"],
        )
    ],
)

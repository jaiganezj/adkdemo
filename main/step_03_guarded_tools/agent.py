import re

from google.adk.agents import Agent

_TICKETS = {
    "T-1042": {"status": "open", "summary": "Laptop replacement request"},
    "T-2081": {"status": "closed", "summary": "VPN access request"},
}
_TICKET_ID = re.compile(r"T-[0-9]{4}")


def lookup_ticket(ticket_id: str) -> dict[str, str]:
    """Look up a workshop ticket by ID (for example, T-1042)."""
    normalized_id = ticket_id.strip().upper()
    if _TICKET_ID.fullmatch(normalized_id) is None:
        return {"error": "Ticket ID must match T- followed by four digits."}

    ticket = _TICKETS.get(normalized_id)
    if ticket is None:
        return {"error": "No mock ticket exists with that ID."}

    return {"ticket_id": normalized_id, **ticket}


root_agent = Agent(
    name="guarded_tools_agent",
    model="gemini-3.5-flash-lite",
    description="A help-desk assistant with a validated, read-only ticket tool.",
    instruction=(
        "Use lookup_ticket to answer ticket-status questions. The tool only "
        "contains workshop mock data. Do not invent ticket details; clearly "
        "explain tool errors."
    ),
    tools=[lookup_ticket],
)

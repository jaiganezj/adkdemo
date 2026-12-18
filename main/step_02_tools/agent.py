from google.adk.agents import Agent

_TEAM_HOURS = {
    "monday": "09:00-17:00",
    "tuesday": "09:00-17:00",
    "wednesday": "09:00-17:00",
    "thursday": "09:00-17:00",
    "friday": "09:00-16:00",
}


def lookup_team_hours(day: str) -> dict[str, str]:
    """Look up the mock support team's hours for a weekday."""
    normalized_day = day.strip().lower()
    hours = _TEAM_HOURS.get(normalized_day)
    if hours is None:
        return {"error": "Hours are available for weekdays only."}
    return {"day": normalized_day, "hours": hours}


root_agent = Agent(
    name="tools_agent",
    model="gemini-3.5-flash-lite",
    description="A help-desk assistant with a read-only support-hours tool.",
    instruction=(
        "Answer questions about support-team hours using the lookup_team_hours "
        "tool. The tool uses workshop mock data; say so if it matters. "
        "If the tool returns an error, explain it without inventing hours."
    ),
    tools=[lookup_team_hours],
)

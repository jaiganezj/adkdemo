from google.adk.agents import Agent

root_agent = Agent(
    name="hello_agent",
    model="gemini-3.5-flash-lite",
    description="A minimal internal help-desk assistant.",
    instruction=(
        "You are a concise internal help-desk assistant. "
        "Answer general questions clearly. Do not claim access to company systems."
    ),
)

"""Structured advisory output and HTML rendering for V4 story reviews."""

import html
import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

CriterionStatus = Literal["PASS", "FAILED"]
CriterionName = Literal[
    "valid_description",
    "gherkin_format",
    "independent",
    "negotiable",
    "valuable",
    "estimable",
    "small",
    "testable",
    "story_points",
]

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


class CriterionAdvice(BaseModel):
    criterion: CriterionName
    source_status: CriterionStatus
    observation: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)
    suggested_text: str | None = None


class StoryAdvice(BaseModel):
    issue_id: str
    source_overall_status: CriterionStatus
    priority_actions: list[str] = Field(min_length=1)
    criteria: list[CriterionAdvice] = Field(
        min_length=len(_CRITERIA),
        max_length=len(_CRITERIA),
    )
    suggested_description: str | None = None
    questions_for_product_owner: list[str] = Field(default_factory=list)
    story_points_guidance: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_criterion_coverage(self) -> "StoryAdvice":
        names = [item.criterion for item in self.criteria]
        if len(set(names)) != len(_CRITERIA) or set(names) != set(_CRITERIA):
            raise ValueError("Advice must cover each V4 criterion exactly once.")
        return self


class StoryAdviceBatch(BaseModel):
    stories: list[StoryAdvice] = Field(min_length=1)


def _escape(value: str) -> str:
    return html.escape(value, quote=True)


def _status_badge(status: CriterionStatus) -> str:
    css_class = "pass" if status == "PASS" else "failed"
    return f'<span class="status {css_class}">{_escape(status)}</span>'


def render_advice_html(batch: StoryAdviceBatch) -> str:
    """Render a self-contained, readable advisory report."""
    sections = "\n".join(_render_story(story) for story in batch.stories)
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Jira Story Improvement Advice</title>
  <style>
    :root {{ color-scheme: light; font-family: system-ui, sans-serif; }}
    body {{ margin: 0; padding: 2rem; background: #f3f6fb; color: #172033; }}
    main {{ max-width: 1050px; margin: auto; padding: 2rem; background: white;
      border: 1px solid #d5deea; border-radius: 12px; }}
    h1, h2, h3 {{ color: #163a63; }}
    .status {{ display: inline-block; padding: .2rem .65rem; border-radius: 1rem;
      font-weight: 700; }}
    .pass {{ color: #14532d; background: #dcfce7; border: 1px solid #86efac; }}
    .failed {{ color: #7f1d1d; background: #fee2e2; border: 1px solid #fca5a5; }}
    .story {{ margin-top: 2rem; padding-top: 1rem; border-top: 2px solid #d5deea; }}
    .actions {{ padding: 1rem; border-left: 4px solid #5b8def; background: #f6f9ff; }}
    table {{ width: 100%; border-collapse: collapse; margin: 1rem 0; }}
    th, td {{ border: 1px solid #cbd5e1; padding: .75rem; text-align: left;
      vertical-align: top; }}
    thead {{ background: #e8f0fc; }}
    tbody tr:nth-child(even) {{ background: #f8fafc; }}
    pre {{ padding: 1rem; white-space: pre-wrap; overflow-wrap: anywhere;
      border: 1px solid #d5deea; border-radius: 8px; background: #f8fafc; }}
    @media (max-width: 700px) {{
      body {{ padding: .5rem; }}
      main {{ padding: 1rem; overflow-x: auto; }}
      table {{ min-width: 700px; }}
    }}
  </style>
</head>
<body>
  <main>
    <h1>Jira Story Improvement Advice</h1>
    <p>Advisory recommendations based on {len(batch.stories)} V4 review(s).
      Suggestions require human review and do not update Jira.</p>
    {sections}
  </main>
</body>
</html>
"""


def _render_story(story: StoryAdvice) -> str:
    actions = "\n".join(
        f"<li>{_escape(action)}</li>" for action in story.priority_actions
    )
    criteria = "\n".join(
        "<tr>"
        f"<th scope=\"row\">{_escape(item.criterion.replace('_', ' ').title())}</th>"
        f"<td>{_status_badge(item.source_status)}</td>"
        f"<td>{_escape(item.observation)}</td>"
        f"<td>{_escape(item.recommendation)}</td>"
        f"<td>{_escape(item.suggested_text or '-')}</td>"
        "</tr>"
        for item in story.criteria
    )
    suggested_description = (
        f"<pre>{_escape(story.suggested_description)}</pre>"
        if story.suggested_description
        else "<p>No rewrite was proposed; preserve the current description.</p>"
    )
    questions = (
        "<ul>"
        + "\n".join(
            f"<li>{_escape(question)}</li>"
            for question in story.questions_for_product_owner
        )
        + "</ul>"
        if story.questions_for_product_owner
        else "<p>None identified.</p>"
    )
    issue_id = _escape(story.issue_id)
    return f"""<section class="story">
    <h2>{issue_id}</h2>
    <p><strong>V4 overall status:</strong>
      {_status_badge(story.source_overall_status)}</p>
    <h3>Priority actions</h3>
    <ol class="actions">{actions}</ol>
    <h3>Advice by criterion</h3>
    <table>
      <thead><tr><th>Criterion</th><th>V4 status</th><th>Observation</th>
        <th>Recommendation</th><th>Suggested wording</th></tr></thead>
      <tbody>{criteria}</tbody>
    </table>
    <h3>Suggested description</h3>
    {suggested_description}
    <h3>Questions for the product owner</h3>
    {questions}
    <h3>Story Points</h3>
    <p>{_escape(story.story_points_guidance)}</p>
  </section>"""


def advice_report_filename(batch: StoryAdviceBatch) -> str:
    if len(batch.stories) == 1:
        issue_id = batch.stories[0].issue_id.strip().upper()
        if re.fullmatch(r"[A-Z][A-Z0-9_]*-[0-9]+", issue_id):
            return f"{issue_id}-improvement-advice.html"
    return "jira-story-improvement-advice.html"

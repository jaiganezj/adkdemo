"""Pydantic review schema and interactive HTML report rendering."""

import html
import re
from typing import Literal

from pydantic import BaseModel, Field

CriterionStatus = Literal["PASS", "FAILED"]


class CriterionResult(BaseModel):
    status: CriterionStatus
    evidence: str = Field(min_length=1)


class InvestAssessment(BaseModel):
    independent: CriterionResult
    negotiable: CriterionResult
    valuable: CriterionResult
    estimable: CriterionResult
    small: CriterionResult
    testable: CriterionResult

    @property
    def status(self) -> CriterionStatus:
        results = (
            self.independent,
            self.negotiable,
            self.valuable,
            self.estimable,
            self.small,
            self.testable,
        )
        return "PASS" if all(item.status == "PASS" for item in results) else "FAILED"


class StoryReview(BaseModel):
    issue_id: str = Field(description="Jira issue key, for example AD-20.")
    description: str = Field(description="Description retrieved from Jira.")
    valid_description: CriterionResult
    gherkin_format: CriterionResult
    invest: InvestAssessment
    story_points: CriterionResult

    @property
    def overall_status(self) -> CriterionStatus:
        results = (
            self.valid_description.status,
            self.gherkin_format.status,
            self.invest.status,
            self.story_points.status,
        )
        return "PASS" if all(status == "PASS" for status in results) else "FAILED"


class StoryReviewBatch(BaseModel):
    reviews: list[StoryReview]
    missing_issue_keys: list[str] = Field(default_factory=list)
    search_total: int | None = Field(
        default=None,
        ge=0,
        description="Total issues reported by Jira search, if search was used.",
    )

    @property
    def overall_status(self) -> CriterionStatus | None:
        if not self.reviews:
            return None
        return (
            "PASS"
            if all(review.overall_status == "PASS" for review in self.reviews)
            else "FAILED"
        )

    @property
    def is_truncated(self) -> bool:
        return self.search_total is not None and self.search_total > len(self.reviews)


def _escape_text(value: str) -> str:
    return html.escape(value, quote=True).replace("\n", "<br>\n")


def _status_badge(status: CriterionStatus) -> str:
    css_class = "pass" if status == "PASS" else "failed"
    marker = "&#x1F7E2;" if status == "PASS" else "&#x1F534;"
    return (
        f'<span class="status {css_class}">{marker} '
        f"{html.escape(status)}</span>"
    )


def _evidence_details(evidence: str) -> str:
    return (
        "<details><summary>View evidence</summary>"
        f"<p>{_escape_text(evidence)}</p></details>"
    )


def render_report_html(batch: StoryReviewBatch) -> str:
    """Render one self-contained report for one or more story reviews."""
    if len(batch.reviews) == 1:
        title = batch.reviews[0].issue_id
    elif batch.reviews:
        title = f"{len(batch.reviews)} stories"
    else:
        title = "No reviewable stories"
    title_id = html.escape(title, quote=True)
    overall_status = (
        _status_badge(batch.overall_status)
        if batch.overall_status
        else "<span class=\"status failed\">No stories reviewed</span>"
    )
    story_sections = "\n".join(
        _render_review_section(review, index)
        for index, review in enumerate(batch.reviews, start=1)
    )
    truncation_notice = ""
    if batch.is_truncated and batch.reviews:
        truncation_notice = (
            '<p class="notice">Jira matched '
            f"{batch.search_total} stories; this report includes "
            f"{len(batch.reviews)} returned by the search.</p>"
        )
    elif batch.reviews and batch.search_total is not None:
        truncation_notice = (
            f"<p>Jira search returned {len(batch.reviews)} of "
            f"{batch.search_total} matching stories.</p>"
        )
    elif batch.missing_issue_keys:
        truncation_notice = (
            '<p class="notice">Jira returned no issue data for the requested '
            "keys listed below.</p>"
        )
    elif batch.search_total == 0:
        truncation_notice = "<p>Jira search returned no matching stories.</p>"
    elif batch.search_total:
        truncation_notice = (
            f'<p class="notice">Jira reported {batch.search_total} matching '
            "issues, but returned no issue data for review.</p>"
        )
    elif not batch.reviews:
        truncation_notice = "<p>No Jira issue data was returned for review.</p>"
    if batch.missing_issue_keys:
        missing_keys = ", ".join(
            html.escape(issue_key, quote=True)
            for issue_key in batch.missing_issue_keys
        )
        truncation_notice += (
            '<p class="notice">Requested issues not found: '
            f"{missing_keys}</p>"
        )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Jira story review — {title_id}</title>
  <style>
    :root {{ color-scheme: light; font-family: system-ui, sans-serif; }}
    body {{ margin: 0; padding: 2rem; background: #f3f6fb; color: #172033; }}
    main {{ max-width: 1000px; margin: auto; padding: 2rem; background: white;
      border: 1px solid #d5deea; border-radius: 12px; }}
    h1, h2 {{ color: #163a63; }}
    .overall {{ margin: 1rem 0; font-size: 1.1rem; }}
    .status {{ display: inline-block; padding: .2rem .65rem; border-radius: 1rem;
      font-weight: 700; white-space: nowrap; }}
    .pass {{ color: #14532d; background: #dcfce7; border: 1px solid #86efac; }}
    .failed {{ color: #7f1d1d; background: #fee2e2; border: 1px solid #fca5a5; }}
    .notice {{ padding: .8rem; border: 1px solid #f59e0b; background: #fffbeb; }}
    .story-review {{ margin-top: 2rem; padding-top: 1rem; border-top: 2px solid #d5deea; }}
    .story-description {{ margin: .5rem 0 1.5rem; padding: 1rem;
      border-left: 4px solid #5b8def; background: #f6f9ff; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 1rem; }}
    th, td {{ border: 1px solid #cbd5e1; padding: .8rem; text-align: left;
      vertical-align: top; }}
    thead {{ background: #e8f0fc; }}
    tbody tr:nth-child(even) {{ background: #f8fafc; }}
    details summary {{ cursor: pointer; color: #2457a7; font-weight: 600; }}
    details p {{ margin-bottom: 0; line-height: 1.5; }}
    .invest-list {{ margin: .5rem 0 0; padding-left: 1.2rem; }}
    .invest-list li {{ margin: .45rem 0; }}
    @media (max-width: 700px) {{
      body {{ padding: .5rem; }}
      main {{ padding: 1rem; overflow-x: auto; }}
      table {{ min-width: 620px; }}
    }}
  </style>
</head>
<body>
  <main>
    <h1>Jira User Story Review</h1>
    <p><strong>Stories in report:</strong> {len(batch.reviews)}</p>
    <p class="overall"><strong>Overall status:</strong> {overall_status}</p>
    {truncation_notice}
    {story_sections or _empty_report_message(batch)}
    <p><small>Generated from read-only Jira issue data.</small></p>
  </main>
</body>
</html>
"""


def _empty_report_message(batch: StoryReviewBatch) -> str:
    if batch.missing_issue_keys:
        return (
            "<p>No reviewable Jira issue data was returned for the requested keys.</p>"
        )
    if batch.search_total:
        return (
            "<p>Jira reported matching issues, but returned no issue data for review.</p>"
        )
    return "<p>No matching Jira stories were found.</p>"


def _render_review_section(review: StoryReview, index: int) -> str:
    """Render one story section within a combined report."""
    criterion_rows = (
        ("Valid description", review.valid_description.status,
         _evidence_details(review.valid_description.evidence)),
        ("Given/When/Then format", review.gherkin_format.status,
         _evidence_details(review.gherkin_format.evidence)),
        ("INVEST", review.invest.status, _render_invest_details(review.invest)),
        ("Story Points (1–13)", review.story_points.status,
         _evidence_details(review.story_points.evidence)),
    )
    rows = "\n".join(
        "<tr>"
        f"<th scope=\"row\">{html.escape(name)}</th>"
        f"<td>{_status_badge(status)}</td>"
        f"<td>{details}</td>"
        "</tr>"
        for name, status, details in criterion_rows
    )
    issue_id = html.escape(review.issue_id, quote=True)
    description = _escape_text(review.description)
    overall_status = _status_badge(review.overall_status)
    return f"""<section class="story-review" id="story-{index}">
    <h2>User Story Review — {issue_id}</h2>
    <p class="overall"><strong>Overall status:</strong> {overall_status}</p>
    <h3>User Story Description</h3>
    <blockquote class="story-description">{description}</blockquote>
    <h3>Criteria</h3>
    <table>
      <thead>
        <tr><th>Criterion</th><th>Status</th><th>Evidence</th></tr>
      </thead>
      <tbody>{rows}</tbody>
    </table>
  </section>"""


def _render_invest_details(invest: InvestAssessment) -> str:
    qualities = (
        ("Independent", invest.independent),
        ("Negotiable", invest.negotiable),
        ("Valuable", invest.valuable),
        ("Estimable", invest.estimable),
        ("Small", invest.small),
        ("Testable", invest.testable),
    )
    items = "\n".join(
        f"<li><strong>{name}:</strong> {_status_badge(result.status)} "
        f"{_escape_text(result.evidence)}</li>"
        for name, result in qualities
    )
    return (
        "<details><summary>View six INVEST assessments</summary>"
        f'<ul class="invest-list">{items}</ul></details>'
    )


def report_filename(issue_id: str) -> str:
    """Build a safe artifact filename from an issue key."""
    normalized = issue_id.strip().upper()
    if re.fullmatch(r"[A-Z][A-Z0-9_]*-[0-9]+", normalized):
        return f"{normalized}-story-review.html"
    return "jira-story-review.html"


def batch_report_filename(batch: StoryReviewBatch) -> str:
    """Choose a stable filename for one story or a combined report."""
    if len(batch.reviews) == 1:
        return report_filename(batch.reviews[0].issue_id)
    return "jira-story-review-batch.html"

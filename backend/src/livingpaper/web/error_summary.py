"""What the top of a page says when a form was refused (partials/error_summary.html)."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ErrorSummary:
    title: str
    messages: list[str] = field(default_factory=list)
    # The id of the first field to correct, if it is on the page.
    field_id: str | None = None

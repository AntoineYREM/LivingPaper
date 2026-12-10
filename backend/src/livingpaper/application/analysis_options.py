"""How the analysis cuts a book and how hard it works (AnalysisOptions in .NET). The defaults suit most models; two can be changed
from the environment (ANALYSIS_PAGES_PER_PART, ANALYSIS_PARALLEL_CALLS) for a small local model or a strict provider."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import timedelta
from enum import StrEnum

PAGES_PER_PART_VARIABLE = "ANALYSIS_PAGES_PER_PART"
PARALLEL_CALLS_VARIABLE = "ANALYSIS_PARALLEL_CALLS"


@dataclass(frozen=True)
class AnalysisOptions:
    # About 20,000 tokens a part: fits the models with a small context window and keeps each call short.
    pages_per_part: int = 40
    # An EPUB has no pages: this many letters stand for one.
    characters_per_page: int = 2000
    # Calls to the model at the same time (the parts, then the profiles).
    max_parallel_calls: int = 3
    # The number of characters kept: the {maxCharacters} of the merge prompt.
    max_characters: int = 10
    # The story of the book, scene by scene, takes between these many words (see story_budget.py).
    min_story_words: int = 800
    max_story_words: int = 3000
    # A story over its budget is asked again this many times, each time with a tighter limit; the shortest is kept.
    story_tightening_retries: int = 2
    # The short summary of the plot takes at most about this many words.
    plot_summary_words: int = 500
    # A reply that cannot be read is asked for again this many times before the analysis stops.
    invalid_reply_retries: int = 2
    # Each part keeps its most important characters. Past this many letters of notes, the merge, the profiles and the summary
    # receive fewer characters per part, so a very long book never overflows the model's context.
    max_characters_per_part: int = 15
    max_notes_letters: int = 150_000
    # A running analysis writes its progress at least this often, so a long call is not taken for a stopped one.
    heartbeat_every: timedelta = timedelta(minutes=1)


class AnalysisOptionsError(Exception):
    """A value of the environment cannot be used: the application stops at start, naming the variable, rather than ignore it."""


def read_analysis_options(environment: Mapping[str, str]) -> AnalysisOptions:
    defaults = AnalysisOptions()
    return replace(
        defaults,
        pages_per_part=_number(environment, PAGES_PER_PART_VARIABLE, defaults.pages_per_part, 1, 1000),
        max_parallel_calls=_number(environment, PARALLEL_CALLS_VARIABLE, defaults.max_parallel_calls, 1, 20),
    )


def _number(environment: Mapping[str, str], name: str, fallback: int, low: int, high: int) -> int:
    text = (environment.get(name) or "").strip()
    if not text:
        return fallback
    if text.isascii() and text.isdigit() and low <= int(text) <= high:
        return int(text)
    raise AnalysisOptionsError(f"{name} must be a whole number from {low} to {high}.")


class AnalysisFailure(StrEnum):
    """Why an analysis stopped. Stored as text in the book (errorCode) and translated by the interface; the detail is a short
    technical text in English that never holds a passage of the book or a secret."""

    # No language model is chosen to analyze books (or its key cannot be read).
    NO_MODEL = "NoModel"
    # The model cannot be reached, or kept failing after the retries. Detail: the HTTP status or the kind of failure.
    MODEL_UNREACHABLE = "ModelUnreachable"
    # The provider refused for good: a wrong key, an unknown model, a bad request (HTTP 400, 401, 403, 404).
    MODEL_REFUSED = "ModelRefused"
    # The model's replies could not be read (not the JSON asked for, or empty) after several tries.
    INVALID_REPLY = "InvalidReply"
    # A reply of the model was far longer than any reply asked for: reading it stopped.
    REPLY_TOO_LONG = "ReplyTooLong"
    # The model's content filter refused a step that has no simpler version (the merge, a profile, the summary).
    CONTENT_FILTERED = "ContentFiltered"
    # The merge found no character in the book.
    NO_CHARACTERS = "NoCharacters"
    # The text of the book is no longer there: it must be sent again.
    TEXT_MISSING = "TextMissing"
    # The prompts file cannot be used. Detail: what to fix (never a prompt text).
    PROMPT_FILE = "PromptFile"
    # The application stopped, or the analysis stopped moving, while it ran.
    INTERRUPTED = "Interrupted"
    # A bug or a disk error. Detail: the kind of error.
    UNEXPECTED = "Unexpected"


class AnalysisError(Exception):
    """An analysis step failed for a reason that stops the analysis. The detail holds no passage of the book and no secret."""

    def __init__(self, failure: AnalysisFailure, detail: str | None = None) -> None:
        super().__init__(f"The analysis stopped: {failure}.")
        self.failure = failure
        self.detail = detail

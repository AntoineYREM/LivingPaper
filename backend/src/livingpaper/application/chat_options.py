"""How the chat finds the passages of a book (docs/specs/rag.md, section 7; RagOptions and RagSettings in .NET), and what the reader
is told when they could not be used as intended."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum

QUERY_MODE_VARIABLE = "RAG_QUERY_MODE"
PASSAGES_VARIABLE = "RAG_PASSAGES"
RERANK_VARIABLE = "RAG_RERANK"
MAX_PASSAGES = 10


class QueryMode(StrEnum):
    # The chat model writes a query that stands alone, from the recent messages.
    REWRITE = "rewrite"
    # The message of the reader and the ones before it, and that message alone: two searches.
    RECENT = "recent"
    # The message of the reader alone.
    LAST = "last"
    # The chat model is given a tool to search the passages, and calls it when it needs it (PAPER-124). A model or a provider
    # that does not take tools gets the passages of the recent mode.
    TOOL = "tool"


class ChatNotice(StrEnum):
    """Said under the reply, in the reader's language. The value is the code the page knows."""

    # The search was made with the recent messages: the query could not be written.
    REWRITE_FAILED = "rewriteFailed"
    # The passages could not be searched: the reply uses the whole story.
    SEARCH_FAILED = "searchFailed"


@dataclass(frozen=True)
class RagOptions:
    """The defaults were chosen on measures (docs/experiments/passages-of-the-book.md, admitting-not-knowing.md): four passages,
    one for the recent messages and three for the last one. The time limits are short: the reader waits for the reply."""

    mode: QueryMode = QueryMode.RECENT
    passages: int = 4
    # RAG_RERANK=jev: a decision model sorts the passages found and fewer are given (docs/specs/rag.md).
    rerank: bool = False
    rewrite_timeout: float = 30.0
    # For the vector of the query and the search together.
    search_timeout: float = 30.0


class RagOptionsError(ValueError):
    """A value of RAG_QUERY_MODE, RAG_PASSAGES or RAG_RERANK that cannot be used: the application stops at start, naming the variable."""


def read_rag_options(environment: Mapping[str, str]) -> RagOptions:
    defaults = RagOptions()
    mode_text = (environment.get(QUERY_MODE_VARIABLE) or "").strip().lower()
    try:
        mode = QueryMode(mode_text) if mode_text else defaults.mode
    except ValueError:
        raise RagOptionsError(f"{QUERY_MODE_VARIABLE} must be rewrite, recent, last or tool.") from None
    text = (environment.get(PASSAGES_VARIABLE) or "").strip()
    if not text:
        passages = defaults.passages
    elif text.isascii() and text.isdigit() and 1 <= int(text) <= MAX_PASSAGES:
        passages = int(text)
    else:
        raise RagOptionsError(f"{PASSAGES_VARIABLE} must be a whole number from 1 to {MAX_PASSAGES}.")
    rerank = (environment.get(RERANK_VARIABLE) or "").strip().lower()
    if rerank not in ("", "jev"):
        raise RagOptionsError(f"{RERANK_VARIABLE} must be jev or empty.")
    return replace(defaults, mode=mode, passages=passages, rerank=rerank == "jev")

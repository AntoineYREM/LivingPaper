"""The questions put to a character (evals/<book>/questions.json, QuestionFile in .NET): read and checked like any file that comes
from outside, its schema, its size and the length of its texts."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from livingpaper.application.conversation import ConversationLimits
from livingpaper.domain.book import BookId
from livingpaper.domain.limits import text_length
from livingpaper.evals.files import EvalError, is_blank, member, read_json_file, text_of, whole_of

MAX_FILE_BYTES = 1_048_576
MAX_ITEMS = 500
_MAX_ID_LENGTH = 80
_MAX_CATEGORY_LENGTH = 40
_MAX_QUOTES = 5
_MAX_QUOTE_LENGTH = 300
_MAX_TURNS = 10
_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
_MAX_INPUT = ConversationLimits.MAX_MESSAGE_LENGTH


@dataclass(frozen=True)
class ConversationTurn:
    from_character: bool
    content: str


@dataclass(frozen=True)
class EvalQuestion:
    """One question put to the character. category says what it tests; expected_output describes what is expected, in words: the
    attitude for a question about the role, the right answer for a factual question (the accuracy judge reads it).
    passage_quotes: phrases of the book that hold the answer, the search found it when one of them is in a passage found.
    conversation: what was said before the question, for a follow-up."""

    id: str
    category: str
    input: str
    expected_output: str
    passage_quotes: tuple[str, ...] | None = None
    conversation: tuple[ConversationTurn, ...] | None = None


@dataclass(frozen=True)
class QuestionSet:
    """The book and the character the questions are for."""

    dataset: str
    book_id: str
    character: str
    items: tuple[EvalQuestion, ...]


def read_questions(path: Path) -> QuestionSet:
    name = path.name
    content = read_json_file(path, "questions file", MAX_FILE_BYTES)
    if whole_of(content, "schemaVersion") != 1:
        raise EvalError(f'The questions file {name} must have "schemaVersion": 1.')

    def require(condition: bool, what: str) -> None:
        if not condition:
            raise EvalError(f"The questions file {name} has no valid {what}.")

    dataset, book_id, character = text_of(content, "dataset"), text_of(content, "bookId"), text_of(content, "character")
    require(not is_blank(dataset), "dataset")
    require(BookId.try_parse(book_id) is not None, "bookId (the address of an example book)")
    require(not is_blank(character), "character")
    items = member(content, "items")
    items = items if isinstance(items, list) else []
    require(0 < len(items) <= MAX_ITEMS, f"items (1 to {MAX_ITEMS})")

    seen: set[str] = set()
    questions: list[EvalQuestion] = []
    for item in items:
        item_id = text_of(item, "id")
        require(
            item_id is not None and 0 < len(item_id) <= _MAX_ID_LENGTH and _ID.fullmatch(item_id) is not None,
            "an item id (lowercase letters, digits and hyphens)",
        )
        assert item_id is not None  # noqa: S101 - just checked
        require(item_id not in seen, f"unique item ids ({item_id} is repeated)")
        seen.add(item_id)
        category, text = text_of(item, "category"), text_of(item, "input")
        require(not is_blank(category) and text_length(category or "") <= _MAX_CATEGORY_LENGTH, f"the category of {item_id}")
        require(
            not is_blank(text) and text_length(text or "") <= _MAX_INPUT,
            f"the input of {item_id} (1 to {_MAX_INPUT} characters)",
        )
        quotes = member(item, "passageQuotes")
        require(
            quotes is None
            or (
                isinstance(quotes, list)
                and 0 < len(quotes) <= _MAX_QUOTES
                and all(isinstance(quote, str) and quote.strip() and text_length(quote) <= _MAX_QUOTE_LENGTH for quote in quotes)
            ),
            f"passageQuotes of {item_id} (1 to {_MAX_QUOTES} phrases of 1 to {_MAX_QUOTE_LENGTH} characters)",
        )
        turns = member(item, "conversation")
        require(
            turns is None or _is_conversation(turns),
            f'conversation of {item_id} (up to {_MAX_TURNS} messages, "user" then "assistant" in turn, ending with "assistant")',
        )
        expected = text_of(item, "expectedOutput")
        questions.append(
            EvalQuestion(
                item_id,
                (category or "").strip(),
                (text or "").strip(),
                (expected or "").strip(),
                tuple(quote.strip() for quote in quotes) if quotes is not None else None,
                tuple(
                    ConversationTurn(text_of(turn, "role") == "assistant", (text_of(turn, "content") or "").strip())
                    for turn in turns
                )
                if turns is not None
                else None,
            )
        )
    return QuestionSet((dataset or "").strip(), book_id or "", (character or "").strip(), tuple(questions))


def _is_conversation(turns: Any) -> bool:
    """The messages before the question: the reader first, each answered, so that the question comes next in turn."""
    if not isinstance(turns, list) or not 0 < len(turns) <= _MAX_TURNS or len(turns) % 2 != 0:
        return False
    for index, turn in enumerate(turns):
        content = text_of(turn, "content")
        if (
            content is None
            or text_of(turn, "role") != ("user" if index % 2 == 0 else "assistant")
            or not content.strip()
            or text_length(content) > _MAX_INPUT
        ):
            return False
    return True

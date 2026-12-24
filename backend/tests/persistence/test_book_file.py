"""The format of data/books/{id}.json, of an export and of an example: the same as the .NET version, in both directions."""

import json
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from livingpaper.domain.book import Book, BookId, BookStatus
from livingpaper.domain.scenery import default_scenery
from livingpaper.persistence.book_file import (
    CURRENT_SCHEMA_VERSION,
    BookFileError,
    book_from_json,
    book_to_document,
    format_timestamp,
    parse_book_file,
)
from tests.persistence.conftest import EXAMPLES, complete_book, new_book

TIMESTAMP_FIELDS = ("sentAt", "startedAt", "updatedAt", "finishedAt")


def to_microseconds(document: dict[str, Any]) -> dict[str, Any]:
    """.NET keeps 7 digits after the second and Python 6: the last one, a tenth of a microsecond, is the only difference allowed."""
    result = dict(document)
    for name in TIMESTAMP_FIELDS:
        if name in result:
            result[name] = re.sub(r"\.(\d{1,6})\d*", r".\1", result[name])
            result[name] = datetime.fromisoformat(result[name]).isoformat()
    return result


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.json")), ids=lambda path: path.stem)
def test_every_example_is_read_and_written_again_with_the_same_content(path: Path) -> None:
    original = json.loads(path.read_text(encoding="utf-8"))

    parsed = parse_book_file(path.read_bytes(), BookId.parse(path.stem))
    written = book_to_document(parsed.book, parsed.passage_index)

    assert parsed.book.status is BookStatus.DONE
    assert parsed.book.characters
    assert parsed.passage_index is not None
    assert to_microseconds(written) == to_microseconds(original)


def test_a_book_written_then_read_is_the_same_book() -> None:
    book = complete_book()
    book.story_summary = "Scene 1. Argan counts his bills."
    book.story_summary_partial = True
    book.plot_summary = "Argan wants a doctor for a son-in-law."
    book.error_code = "x"
    book.embedding_tokens = 5
    book.index_done, book.index_total = 2, 3

    assert book_from_json(json.dumps(book_to_document(book)).encode(), book.id) == book


def test_the_scenery_of_a_book_is_kept_in_its_file() -> None:
    book = complete_book()
    book.scenery = default_scenery("argan", [1, 2])

    assert book_from_json(json.dumps(book_to_document(book)).encode(), book.id).scenery == book.scenery


@pytest.mark.parametrize("scenery", ["night", 4, ["sky"], {}, {"landscape": "sea"}])
def test_a_scenery_that_draws_nothing_never_refuses_a_book(scenery: object) -> None:
    book = complete_book()
    document = {**book_to_document(book), "scenery": scenery}

    assert book_from_json(json.dumps(document).encode(), book.id).scenery is None


def test_the_file_holds_only_the_documented_fields() -> None:
    document = book_to_document(complete_book())

    assert list(document) == [
        "schemaVersion",
        "id",
        "title",
        "fileName",
        "summary",
        "status",
        "partsDone",
        "partsTotal",
        "profilesDone",
        "profilesTotal",
        "providerName",
        "model",
        "partsSkipped",
        "inputTokens",
        "cachedInputTokens",
        "outputTokens",
        "sentAt",
        "startedAt",
        "updatedAt",
        "finishedAt",
        "characters",
    ]
    assert document["schemaVersion"] == CURRENT_SCHEMA_VERSION == 4
    assert document["status"] == "Done"
    assert list(document["characters"][0]) == ["position", "name", "shortDescription", "chatProfile"]


def test_the_flags_and_counters_of_a_running_analysis_are_written_only_when_they_say_something() -> None:
    book = new_book()
    quiet = book_to_document(book)
    book.story_try, book.story_tries, book.story_written, book.story_summary_partial = 2, 3, True, True
    busy = book_to_document(book)

    for name in ("storyTry", "storyTries", "storyWritten", "storySummaryPartial", "embeddingTokens", "indexDone", "indexTotal"):
        assert name not in quiet
    assert (busy["storyTry"], busy["storyTries"], busy["storyWritten"], busy["storySummaryPartial"]) == (2, 3, True, True)


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 11, 26, 21, 10, 35, 202841, tzinfo=UTC), "2026-11-26T21:10:35.202841+00:00"),
        (datetime(2026, 11, 26, 21, 10, 35, 238610, tzinfo=UTC), "2026-11-26T21:10:35.23861+00:00"),
        (datetime(2026, 11, 26, 21, 10, 35, tzinfo=UTC), "2026-11-26T21:10:35+00:00"),
        (datetime(2026, 11, 26, 21, 10, 35, 500000, tzinfo=timezone(timedelta(hours=1))), "2026-11-26T21:10:35.5+01:00"),
    ],
)
def test_a_moment_is_written_as_dotnet_writes_it(moment: datetime, expected: str) -> None:
    assert format_timestamp(moment) == expected


def test_a_moment_with_seven_digits_is_read() -> None:
    document = book_to_document(new_book())
    document["sentAt"] = "2026-11-26T21:10:35.2028411+00:00"

    book = book_from_json(json.dumps(document).encode(), BookId.parse(document["id"]))

    assert book.sent_at == datetime(2026, 11, 26, 21, 10, 35, 202841, tzinfo=UTC)


def valid_document() -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "id": "le-malade",
        "title": "t",
        "fileName": "f",
        "status": "Done",
        "sentAt": "2026-11-11T12:00:00+00:00",
        "updatedAt": "2026-11-11T12:00:00+00:00",
        "characters": [],
    }


def reason_of(content: bytes | str, book_id: str = "le-malade") -> str:
    with pytest.raises(BookFileError) as error:
        book_from_json(content.encode() if isinstance(content, str) else content, BookId.parse(book_id))
    return error.value.reason


def test_files_of_every_schema_version_are_read() -> None:
    for version in range(1, 5):
        assert book_from_json(json.dumps(valid_document() | {"schemaVersion": version}).encode(), BookId.parse("le-malade"))


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("{ this is not json", "the file is not valid JSON for a book"),
        ("", "the file is not valid JSON for a book"),
        ("[]", "the file is not valid JSON for a book"),
        ("null", "the file is empty"),
        ('{"schemaVersion": 999, "id": "ID"}', "unsupported schemaVersion 999"),
        ('{"id": "le-malade"}', "unsupported schemaVersion 0"),
    ],
)
def test_a_file_that_is_not_a_book_says_why(content: str, reason: str) -> None:
    assert reason_of(content) == reason


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"id": "another-book"}, "the id in the file does not match its name"),
        ({"id": "../le-malade"}, "the id in the file does not match its name"),
        ({"title": None}, "a required field is missing"),
        ({"sentAt": None}, "a required field is missing"),
        ({"characters": None}, "a required field is missing"),
        ({"status": "Exploded"}, "unknown status"),
        ({"status": "done"}, "unknown status"),
        ({"partsDone": -1}, "a number is out of range"),
        ({"storyTry": -1}, "a number is out of range"),
        ({"characters": [None]}, "a number is out of range"),
        ({"characters": [{"position": 0, "name": "A", "shortDescription": "d", "chatProfile": "p"}]}, "a number is out of range"),
        ({"title": "t" * 301}, "text longer than allowed: title"),
        ({"partsDone": "3"}, "the file is not valid JSON for a book"),
        ({"partsDone": 3.5}, "the file is not valid JSON for a book"),
        ({"partsDone": None}, "the file is not valid JSON for a book"),
        ({"title": 42}, "the file is not valid JSON for a book"),
        ({"sentAt": "yesterday"}, "the file is not valid JSON for a book"),
    ],
)
def test_a_book_that_is_not_acceptable_says_why(change: dict[str, Any], reason: str) -> None:
    document = valid_document()
    for name, value in change.items():
        if value is None and name in {"title", "sentAt", "characters"}:
            del document[name]
        else:
            document[name] = value

    assert reason_of(json.dumps(document)) == reason


def test_an_unknown_field_is_ignored_and_a_missing_character_text_is_empty() -> None:
    document = valid_document() | {"futureField": [1, 2], "characters": [{"position": 1, "name": "Argan"}]}

    book = book_from_json(json.dumps(document).encode(), BookId.parse("le-malade"))

    assert book.characters[0].short_description == ""
    assert book.characters[0].chat_profile == ""


def test_a_moment_without_offset_is_taken_as_utc() -> None:
    document = valid_document() | {"sentAt": "2026-11-11T12:00:00"}

    book = book_from_json(json.dumps(document).encode(), BookId.parse("le-malade"))

    assert book.sent_at == datetime(2026, 11, 11, 12, tzinfo=UTC)


def test_the_status_and_the_dates_are_read() -> None:
    book: Book = book_from_json(json.dumps(valid_document() | {"status": "Running"}).encode(), BookId.parse("le-malade"))

    assert book.status is BookStatus.RUNNING
    assert book.updated_at == datetime(2026, 11, 11, 12, tzinfo=UTC)

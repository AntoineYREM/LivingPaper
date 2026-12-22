"""PAPER-164: the texts of the pages of a book, translated once and kept with it."""

import json
from pathlib import Path
from typing import Any

import pytest

from livingpaper.application.book_translator import read_translation
from livingpaper.domain.book import Book, BookId, BookTexts
from livingpaper.persistence.book_file import BookFileError, book_from_json, book_to_document, book_to_json
from tests.samples import complete_book


def _reply(book: Book, **changes: Any) -> str:
    characters = [{"position": item.position, "shortDescription": f"FR {item.name}"} for item in book.characters]
    return "Voici :\n```json\n" + json.dumps({"summary": "Un phare.", "characters": characters, **changes}) + "\n```"


def test_a_reply_is_read_only_when_it_translates_everything() -> None:
    book = complete_book()
    read = read_translation(_reply(book), book)

    assert read is not None and read.summary == "Un phare."
    assert set(read.descriptions) == {item.position for item in book.characters}
    for broken in (
        "no json",
        "{}",
        _reply(book, summary=" "),
        _reply(book, characters=[]),
        _reply(book, characters=[{"position": 1, "shortDescription": 3}]),
        _reply(book, characters="x"),
    ):
        assert read_translation(broken, book) is None


def test_a_translation_is_kept_in_the_file_and_english_is_the_fallback() -> None:
    book = complete_book()
    first = book.characters[0]
    book.translations = {"fr": BookTexts(None, {first.position: "La gardienne."})}
    read = book_from_json(book_to_json(book), book.id)

    assert read.translations == book.translations
    assert (read.description_in(first, "fr").text, read.description_in(first, "fr").language) == ("La gardienne.", "fr")
    assert (read.description_in(first, "en").text, read.description_in(first, "de").language) == (first.short_description, "en")
    summary = read.summary_in("fr")
    assert summary is not None and summary.language == "en" and summary.text == book.summary
    assert read.is_told_in("en") and not read.is_told_in("fr")


@pytest.mark.parametrize(
    "translations",
    [
        {"fran\u00e7ais": {"characters": []}},
        {"en": {"characters": []}},
        {"fr": {"characters": [{"position": 99, "shortDescription": "x"}]}},
        {"fr": {"characters": [{"position": 1, "shortDescription": "x" * 901}]}},
        {"fr": {"summary": "x" * 801}},
        {"fr": "text"},
        ["fr"],
    ],
)
def test_a_file_with_wrong_translations_is_refused(translations: object) -> None:
    book = complete_book()
    document = {**book_to_document(book), "translations": translations}

    with pytest.raises(BookFileError):
        book_from_json(json.dumps(document).encode(), book.id)


@pytest.mark.parametrize("name", ["madame-bovary", "cyrano-de-bergerac", "alice-s-adventures-in-wonderland"])
def test_the_shipped_books_are_told_in_french(name: str) -> None:
    path = Path(__file__).parents[3] / "examples" / f"{name}.json"
    book = book_from_json(path.read_bytes(), BookId.parse(name))

    assert book.is_told_in("fr")

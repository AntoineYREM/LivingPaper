"""0.3.0: a book that still has 32 random characters as its address is renamed after its title, at start."""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from livingpaper.domain.book import Book, BookId
from livingpaper.persistence.book_address_migration import migrate_book_addresses
from livingpaper.persistence.book_file import book_to_document
from livingpaper.persistence.json_book_repository import JsonBookRepository
from tests.persistence.conftest import NOW, new_book


@pytest.fixture
def books(tmp_path: Path) -> Path:
    path = tmp_path / "books"
    path.mkdir()
    return path


@pytest.fixture
def uploads(tmp_path: Path) -> Path:
    return tmp_path / "uploads"


def old_book(books: Path, title: str = "Cyrano de Bergerac", days_ago: int = 0, schema_version: int = 2) -> Book:
    book = new_book(NOW - timedelta(days=days_ago), title)
    document = book_to_document(book)
    document["schemaVersion"] = schema_version
    (books / f"{book.id}.json").write_text(json.dumps(document), encoding="utf-8")
    return book


def migrate(books: Path, uploads: Path, reserved: list[str] | None = None) -> list[tuple[str, str]]:
    return migrate_book_addresses(books, uploads, reserved or [])


def test_a_book_with_an_old_id_is_renamed_after_its_title_in_its_file_and_inside_it(books: Path, uploads: Path) -> None:
    book = old_book(books)

    moved = migrate(books, uploads)

    assert moved == [(str(book.id), "cyrano-de-bergerac")]
    assert not (books / f"{book.id}.json").exists()
    document = json.loads((books / "cyrano-de-bergerac.json").read_text(encoding="utf-8"))
    assert document["id"] == "cyrano-de-bergerac"
    assert document["schemaVersion"] == 4


def test_the_renamed_book_is_read_by_the_repository(books: Path, uploads: Path) -> None:
    old_book(books)

    migrate(books, uploads)

    book = JsonBookRepository(books).get(BookId.parse("cyrano-de-bergerac"))
    assert book is not None
    assert book.title == "Cyrano de Bergerac"


def test_the_steps_and_the_waiting_text_follow_the_book(books: Path, uploads: Path) -> None:
    book = old_book(books)
    (books / f"{book.id}.steps.json").write_text("{}", encoding="utf-8")
    uploads.mkdir()
    (uploads / f"{book.id}.txt").write_text("text", encoding="utf-8")

    migrate(books, uploads)

    assert (books / "cyrano-de-bergerac.steps.json").exists()
    assert (uploads / "cyrano-de-bergerac.txt").read_text(encoding="utf-8") == "text"


def test_two_books_of_the_same_slug_the_oldest_keeps_the_address(books: Path, uploads: Path) -> None:
    newer = old_book(books, days_ago=0)
    older = old_book(books, days_ago=3)

    moved = dict(migrate(books, uploads))

    assert moved[str(older.id)] == "cyrano-de-bergerac"
    assert moved[str(newer.id)] == "cyrano-de-bergerac-2"


def test_a_book_does_not_take_the_address_of_an_example_or_of_another_file(books: Path, uploads: Path) -> None:
    (books / "le-malade.json").write_text("{}", encoding="utf-8")
    first = old_book(books, "Cyrano de Bergerac")
    second = old_book(books, "Le Malade")

    moved = dict(migrate(books, uploads, reserved=["cyrano-de-bergerac"]))

    assert moved[str(first.id)] == "cyrano-de-bergerac-2"
    assert moved[str(second.id)] == "le-malade-2"


def test_a_book_that_already_has_a_slug_is_left_alone_and_running_again_changes_nothing(books: Path, uploads: Path) -> None:
    old_book(books)
    migrate(books, uploads)
    before = sorted(path.name for path in books.iterdir())

    assert migrate(books, uploads) == []
    assert sorted(path.name for path in books.iterdir()) == before


@pytest.mark.parametrize("content", ["{", "[]", '{"id": 3}', '{"title": "x"}'])
def test_a_file_that_is_not_a_book_is_left_where_it_is(books: Path, uploads: Path, content: str) -> None:
    name = f"{BookId.new()}.json"
    (books / name).write_text(content, encoding="utf-8")

    assert migrate(books, uploads) == []
    assert (books / name).read_text(encoding="utf-8") == content


def test_a_file_whose_id_is_not_its_name_is_left_where_it_is(books: Path, uploads: Path) -> None:
    book = old_book(books)
    renamed = books / f"{BookId.new()}.json"
    (books / f"{book.id}.json").rename(renamed)

    assert migrate(books, uploads) == []
    assert renamed.exists()


def test_with_no_books_folder_nothing_happens(tmp_path: Path) -> None:
    assert migrate_book_addresses(tmp_path / "none", tmp_path / "uploads", []) == []

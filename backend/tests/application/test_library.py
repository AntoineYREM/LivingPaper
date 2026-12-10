from datetime import timedelta
from pathlib import Path

import pytest

from livingpaper.application.books import BookLookup
from livingpaper.application.library import Library
from livingpaper.domain.book import Book, BookId, BookStatus
from livingpaper.persistence.json_book_repository import JsonBookRepository
from livingpaper.persistence.json_example_catalog import JsonExampleCatalog
from tests.samples import EXAMPLES, NOW, complete_book, new_book


class Queue:
    def __init__(self, *queued: BookId) -> None:
        self.queued = set(queued)

    def is_queued(self, book_id: BookId) -> bool:
        return book_id in self.queued


def library(tmp_path: Path, queue: Queue | None = None, minutes_later: int = 0) -> Library:
    return Library(
        JsonBookRepository(tmp_path / "books"),
        JsonExampleCatalog(EXAMPLES),
        queue or Queue(),
        clock=lambda: NOW + timedelta(minutes=minutes_later),
    )


def test_find_gives_a_book_of_the_library_first_then_an_example(tmp_path: Path) -> None:
    lib = library(tmp_path)
    mine = complete_book()
    lib.books.save(mine)
    example = lib.list_examples().books[0]

    found_mine = lib.find(mine.id)
    found_example = lib.find(example.id)

    assert found_mine is not None and not found_mine.is_example
    assert found_example is not None and found_example.is_example
    assert lib.find(BookId.parse("nothing-here")) is None


def test_the_examples_are_not_in_the_library(tmp_path: Path) -> None:
    lib = library(tmp_path)

    assert lib.list().books == []
    assert lib.list_examples().books


def running(updated_minutes: int = 0) -> Book:
    book = new_book()
    book.status = BookStatus.RUNNING
    book.updated_at = NOW + timedelta(minutes=updated_minutes)
    return book


@pytest.mark.parametrize(
    ("status", "queued", "expected"),
    [
        (BookStatus.WAITING, True, False),
        (BookStatus.WAITING, False, True),
        (BookStatus.RUNNING, True, False),
        (BookStatus.RUNNING, False, True),
        (BookStatus.DONE, False, False),
        (BookStatus.FAILED, False, False),
    ],
)
def test_a_book_not_in_the_queue_was_cut_by_a_restart(tmp_path: Path, status: BookStatus, queued: bool, expected: bool) -> None:
    book = running()
    book.status = status

    assert library(tmp_path, Queue(book.id) if queued else None).is_interrupted(book) is expected


def test_a_running_book_that_has_not_moved_for_ten_minutes_is_stuck(tmp_path: Path) -> None:
    book = running()

    assert not library(tmp_path, Queue(book.id), minutes_later=10).is_interrupted(book)
    assert library(tmp_path, Queue(book.id), minutes_later=11).is_interrupted(book)


def test_the_export_of_a_shipped_example_holds_its_passages_and_a_book_of_the_library_none_yet(tmp_path: Path) -> None:
    lib = library(tmp_path)
    mine = complete_book()
    lib.books.save(mine)
    example = lib.list_examples().books[0]

    assert lib.holds_passages(BookLookup(example, is_example=True))
    assert not lib.holds_passages(BookLookup(mine, is_example=False))

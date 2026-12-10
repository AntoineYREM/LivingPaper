"""Adding and deleting a book (the .NET BookServiceTests), with a fake reader and the real JSON storage."""

import threading
from pathlib import Path

import pytest

from livingpaper.application.book_service import MAX_BOOK_BYTES, UNTITLED_BOOK, BookService
from livingpaper.application.book_text import BookReadError, BookRejection, BookText
from livingpaper.domain.book import BookStatus
from livingpaper.domain.limits import BookLimits
from livingpaper.persistence.file_book_text_store import FileBookTextStore
from livingpaper.persistence.json_book_repository import JsonBookRepository
from livingpaper.persistence.json_example_catalog import JsonExampleCatalog
from tests.samples import EXAMPLES, NOW, FakeQueue

FILE = b"%PDF- a book"


class Reader:
    def __init__(
        self, title: str | None = "The Lighthouse", text: str = "Lina climbs the steps.", error: BookRejection | None = None
    ):
        self.result = BookText(title, text)
        self.error = error
        self.calls = 0

    def extract(self, content: bytes) -> BookText:
        self.calls += 1
        if self.error:
            raise BookReadError(self.error)
        return self.result


def service(tmp_path: Path, reader: Reader | None = None, queue: FakeQueue | None = None) -> BookService:
    return BookService(
        JsonBookRepository(tmp_path / "books"),
        FileBookTextStore(tmp_path / "uploads"),
        reader or Reader(),
        JsonExampleCatalog(EXAMPLES),
        queue or FakeQueue(),
        clock=lambda: NOW,
    )


def test_a_book_is_created_waiting_for_its_analysis_with_its_text_kept_apart_and_queued(tmp_path: Path) -> None:
    queue = FakeQueue()
    books = service(tmp_path, queue=queue)

    result = books.add(FILE, "phare.epub", None, replace=False)

    book = result.added
    assert book is not None and (book.title, book.file_name, book.status, book.sent_at) == (
        "The Lighthouse",
        "phare.epub",
        BookStatus.WAITING,
        NOW,
    )
    assert str(book.id) == "the-lighthouse" and not result.replaced
    assert books.texts.read(book.id) == "Lina climbs the steps."
    assert "Lina" not in (tmp_path / "books" / "the-lighthouse.json").read_text(encoding="utf-8")
    assert queue.enqueued == [book.id]


@pytest.mark.parametrize(
    ("typed", "file_name", "read_title", "expected"),
    [
        ("Typed", "a.epub", "Of the file", "Typed"),
        (None, "lighthouse.epub", None, "lighthouse"),
        ("   ", "My Book.pdf", None, "My Book"),
        (None, "no-extension", None, "no-extension"),
        (None, None, None, UNTITLED_BOOK),
        ("Line\none\tand   two\u0000\u0007", None, None, "Line one and two"),
    ],
)
def test_the_title_typed_beats_the_one_of_the_file_then_the_file_name(
    tmp_path: Path, typed: str | None, file_name: str | None, read_title: str | None, expected: str
) -> None:
    added = service(tmp_path, Reader(read_title)).add(FILE, file_name, typed, replace=False).added

    assert added is not None and added.title == expected


def test_a_title_or_a_file_name_too_long_is_cut_not_refused(tmp_path: Path) -> None:
    added = service(tmp_path).add(FILE, "x" * 400 + ".epub", " ".join(["word"] * 200), replace=False).added

    assert added is not None and len(added.title) <= BookLimits.TITLE and len(added.file_name) <= BookLimits.FILE_NAME


@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        (r"C:\fakepath\Le Phare.epub", "Le Phare.epub"),
        ("/home/user/Le Phare.epub", "Le Phare.epub"),
        ("../../etc/passwd", "passwd"),
        ("bad\nname\u0000.epub", "badname.epub"),
    ],
)
def test_the_file_name_keeps_no_folder_and_no_control_character(tmp_path: Path, sent: str, expected: str) -> None:
    added = service(tmp_path).add(FILE, sent, None, replace=False).added

    assert added is not None and added.file_name == expected


def test_no_file_a_file_too_large_or_one_that_cannot_be_read_is_refused_and_nothing_is_kept(tmp_path: Path) -> None:
    reader = Reader(error=BookRejection.SCANNED_PDF)
    books = service(tmp_path, reader)

    assert books.add(None, "a", None, False).rejection == BookRejection.EMPTY
    assert books.add(b"", "a", None, False).rejection == BookRejection.EMPTY
    assert books.add(b"x" * (MAX_BOOK_BYTES + 1), "a", None, False).rejection == BookRejection.TOO_LARGE
    assert reader.calls == 0
    assert books.add(FILE, "a", None, False).rejection == BookRejection.SCANNED_PDF
    assert books.books.list().books == [] and not (tmp_path / "uploads").exists()


def test_a_file_of_exactly_the_limit_is_accepted(tmp_path: Path) -> None:
    assert service(tmp_path).add(b"x" * MAX_BOOK_BYTES, "a", None, False).added is not None


def test_a_book_of_the_same_title_is_refused_unless_replace_and_replacing_keeps_the_address(tmp_path: Path) -> None:
    queue = FakeQueue()
    books = service(tmp_path, queue=queue)
    first = books.add(FILE, "a.epub", "Le Phare", False).added
    assert first is not None

    assert books.add(FILE, "b.epub", "  le   PHARE ", False).rejection == BookRejection.DUPLICATE
    result = service(tmp_path, Reader(text="The new text."), queue).add(FILE, "b.epub", "LE PHARE", True)

    assert result.replaced and result.added is not None and result.added.id == first.id
    assert [book.file_name for book in books.books.list().books] == ["b.epub"]
    assert books.texts.read(first.id) == "The new text."
    assert queue.cancelled == [first.id] and queue.enqueued == [first.id, first.id]


def test_replace_with_nothing_there_just_adds_the_book(tmp_path: Path) -> None:
    result = service(tmp_path).add(FILE, "a", "Alone", True)

    assert result.added is not None and not result.replaced


def test_a_title_of_an_example_takes_another_address(tmp_path: Path) -> None:
    example = JsonExampleCatalog(EXAMPLES).list().books[0]

    added = service(tmp_path).add(FILE, "a", example.title, False).added

    assert added is not None and str(added.id) == f"{example.id}-2"


def test_if_the_book_cannot_be_saved_its_text_is_not_left_behind(tmp_path: Path) -> None:
    books = service(tmp_path)

    def broken(book: object) -> None:
        raise OSError("disk full")

    books.books.save = broken  # type: ignore[method-assign]
    with pytest.raises(OSError):
        books.add(FILE, "a", "Lost", False)

    assert not list((tmp_path / "uploads").glob("*.txt"))


def test_two_sends_of_the_same_title_at_once_add_one_book(tmp_path: Path) -> None:
    books = service(tmp_path)
    results = []
    threads = [threading.Thread(target=lambda: results.append(books.add(FILE, "a", "Twins", False))) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(result.rejection is None for result in results) == [False, True]


def test_deleting_stops_the_analysis_then_removes_the_book_and_its_text(tmp_path: Path) -> None:
    queue = FakeQueue()
    books = service(tmp_path, queue=queue)
    book = books.add(FILE, "a", "Gone", False).added
    assert book is not None

    assert books.delete(book.id)
    assert queue.cancelled == [book.id] and books.books.get(book.id) is None and books.texts.read(book.id) is None
    books.texts.save(book.id, "left over")
    assert not books.delete(book.id) and books.texts.read(book.id) is None

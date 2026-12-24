"""Adding and deleting a book, retrying its analysis and finding again what a restart cut (the .NET BookServiceTests), with a fake
reader and the real JSON storage."""

import asyncio
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from livingpaper.application.book_indexer import BookIndexer
from livingpaper.application.book_service import MAX_BOOK_BYTES, UNTITLED_BOOK, BookService
from livingpaper.application.book_text import BookReadError, BookRejection, BookText
from livingpaper.application.chat_models import ChatFailureKind, ChatProviderError
from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    IndexFailure,
    PassageIndexProblem,
    PassagesState,
    StoredPassage,
)
from livingpaper.domain.book import Book, BookId, BookStatus
from livingpaper.domain.character_validation import CharacterDraft
from livingpaper.domain.limits import BookLimits
from livingpaper.domain.scenery import CharacterLook, CharacterWords, Landscape, Scenery
from livingpaper.persistence.file_book_text_store import FileBookTextStore
from livingpaper.persistence.json_book_repository import JsonBookRepository
from livingpaper.persistence.json_example_catalog import JsonExampleCatalog
from tests.analysis_fakes import EMBEDDING, ChosenModel, FakeEmbeddings, MemoryPassageIndex
from tests.samples import EXAMPLES, NOW, FakeQueue, complete_book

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


class Steps:
    def __init__(self) -> None:
        self.forgotten: list[BookId] = []

    def forget(self, book_id: BookId) -> None:
        self.forgotten.append(book_id)


def service(
    tmp_path: Path,
    reader: Reader | None = None,
    queue: FakeQueue | None = None,
    steps: Steps | None = None,
    passages: MemoryPassageIndex | None = None,
    embeddings: FakeEmbeddings | None = None,
) -> BookService:
    indexer = None
    if passages is not None:
        indexer = BookIndexer(passages, ChosenModel(embedding=EMBEDDING), embeddings or FakeEmbeddings())
    return BookService(
        JsonBookRepository(tmp_path / "books"),
        FileBookTextStore(tmp_path / "uploads"),
        reader or Reader(),
        JsonExampleCatalog(EXAMPLES),
        queue or FakeQueue(),
        steps,
        clock=lambda: NOW,
        passages=passages,
        indexer=indexer,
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


def test_deleting_or_replacing_a_book_forgets_the_steps_of_its_analysis(tmp_path: Path) -> None:
    steps = Steps()
    books = service(tmp_path, steps=steps)
    first = books.add(FILE, "a", "Gone", False).added
    assert first is not None

    books.add(FILE, "a", "Gone", True)
    assert steps.forgotten == [first.id]
    books.delete(first.id)
    assert steps.forgotten == [first.id, first.id]


def stored(books: BookService, status: BookStatus, minutes_ago: int = 0, text: str | None = "The text.") -> Book:
    book = Book(BookId.new(), f"Book {status}", "book.pdf", NOW - timedelta(minutes=minutes_ago))
    book.status = status
    book.updated_at = book.sent_at
    if status == BookStatus.FAILED:
        book.error_code, book.error_detail = "ModelUnreachable", "HTTP 503"
        book.finished_at = NOW
    books.books.save(book)
    if text is not None:
        books.texts.save(book.id, text)
    return book


def test_a_failed_analysis_is_retried_waiting_again_without_its_error_and_queued(tmp_path: Path) -> None:
    queue = FakeQueue()
    books = service(tmp_path, queue=queue)
    book = stored(books, BookStatus.FAILED)

    assert books.retry(book.id)

    again = books.books.get(book.id)
    assert again is not None
    assert (again.status, again.error_code, again.error_detail, again.finished_at) == (BookStatus.WAITING, None, None, None)
    assert again.updated_at == NOW
    assert queue.cancelled == [book.id] and queue.enqueued == [book.id]


def test_an_interrupted_analysis_is_retried_a_stuck_one_is_stopped_first(tmp_path: Path) -> None:
    stuck_queue = FakeQueue()
    books = service(tmp_path, queue=stuck_queue)
    cut = stored(books, BookStatus.RUNNING)
    stuck = stored(books, BookStatus.RUNNING, minutes_ago=11)
    stuck_queue.queued.add(stuck.id)

    assert books.retry(cut.id) and books.retry(stuck.id)
    assert stuck.id in stuck_queue.cancelled


@pytest.mark.parametrize("status", [BookStatus.DONE, BookStatus.WAITING, BookStatus.RUNNING])
def test_an_analysis_that_is_done_or_still_moving_is_not_retried(tmp_path: Path, status: BookStatus) -> None:
    queue = FakeQueue()
    books = service(tmp_path, queue=queue)
    book = stored(books, status)
    queue.queued.add(book.id)

    assert not books.retry(book.id)
    assert queue.enqueued == []


def test_a_book_whose_text_is_gone_or_that_does_not_exist_is_not_retried(tmp_path: Path) -> None:
    books = service(tmp_path)

    assert not books.retry(stored(books, BookStatus.FAILED, text=None).id)
    assert not books.retry(BookId.new())


def test_at_start_a_running_book_is_interrupted_and_the_waiting_ones_are_queued_oldest_first(tmp_path: Path) -> None:
    queue = FakeQueue()
    books = service(tmp_path, queue=queue)
    running = stored(books, BookStatus.RUNNING)
    newer = stored(books, BookStatus.WAITING, minutes_ago=1)
    older = stored(books, BookStatus.WAITING, minutes_ago=5)
    done = stored(books, BookStatus.DONE)

    books.recover()

    cut = books.books.get(running.id)
    assert cut is not None and (cut.status, cut.error_code) == (BookStatus.FAILED, "Interrupted")
    assert queue.enqueued == [older.id, newer.id]
    kept = books.books.get(done.id)
    assert kept is not None and kept.status == BookStatus.DONE


# ---- The passages ----

PASSAGES = [StoredPassage(number, f"Passage {number}.", ()) for number in range(1, 4)]


def done_with_passages(books: BookService, passages: MemoryPassageIndex) -> Book:
    book = stored(books, BookStatus.DONE, text=None)
    passages.save_passages(BookKey(BookShelf.LIBRARY, str(book.id)), PASSAGES)
    return book


def test_deleting_a_book_removes_its_passages_even_when_the_index_cannot_be_used(tmp_path: Path) -> None:
    passages = MemoryPassageIndex()
    books = service(tmp_path, passages=passages)
    kept, other = done_with_passages(books, passages), done_with_passages(books, passages)

    assert books.delete(kept.id)
    assert passages.get_state(BookKey(BookShelf.LIBRARY, str(kept.id))) is None
    passages.problem = PassageIndexProblem.FILE_UNUSABLE
    assert books.delete(other.id) and books.books.get(other.id) is None


def test_a_book_whose_passages_are_not_indexed_is_queued_for_indexing_with_their_count(tmp_path: Path) -> None:
    queue = FakeQueue()
    passages = MemoryPassageIndex()
    books = service(tmp_path, queue=queue, passages=passages)
    book = done_with_passages(books, passages)
    book.index_error_code = str(IndexFailure.KEY_REFUSED)
    books.books.save(book)

    assert books.reindex(book.id)

    saved = books.books.get(book.id)
    assert saved is not None and (saved.index_done, saved.index_total, saved.index_error_code) == (0, 3, None)
    assert queue.indexing == [book.id]
    view = books.describe_passages(saved)
    assert view is not None and view.state == PassagesState.INDEXING
    assert not books.reindex(book.id)  # Already in the queue.


def test_indexed_passages_missing_ones_or_an_unfinished_book_are_not_indexed_again(tmp_path: Path) -> None:
    queue = FakeQueue()
    passages = MemoryPassageIndex()
    books = service(tmp_path, queue=queue, passages=passages)
    indexed = done_with_passages(books, passages)
    passages.save_vectors(BookKey(BookShelf.LIBRARY, str(indexed.id)), "bge-m3", [[1.0], [2.0], [3.0]])
    without = stored(books, BookStatus.DONE)
    running = stored(books, BookStatus.RUNNING)

    assert not any(books.reindex(book.id) for book in (indexed, without, running))
    assert not books.reindex(BookId.new()) and queue.indexing == []
    assert books.describe_passages(running) is None


def test_the_worker_indexes_a_book_and_writes_where_it_is_on_the_book(tmp_path: Path) -> None:
    passages = MemoryPassageIndex()
    embeddings = FakeEmbeddings()
    books = service(tmp_path, passages=passages, embeddings=embeddings)
    book = done_with_passages(books, passages)

    asyncio.run(books.index(book.id))

    saved = books.books.get(book.id)
    assert saved is not None and saved.status == BookStatus.DONE and saved.embedding_tokens == 10
    view = books.describe_passages(saved)
    assert view is not None and view.state == PassagesState.INDEXED
    embeddings.failure = ChatProviderError(ChatFailureKind.UNREACHABLE, "down")
    passages.save_passages(BookKey(BookShelf.LIBRARY, str(book.id)), PASSAGES)
    asyncio.run(books.index(book.id))
    failed = books.books.get(book.id)
    assert failed is not None and failed.index_error_code == str(IndexFailure.MODEL_UNREACHABLE)


def test_a_character_saved_while_an_indexing_writes_its_progress_is_kept(tmp_path: Path) -> None:
    books = service(tmp_path)
    book = complete_book()
    books.books.save(book)
    started, go = threading.Event(), threading.Event()

    def progress(current: Book) -> None:
        # The indexing has read the book and is about to write it back.
        started.set()
        go.wait(2)
        current.index_done = 5

    indexing = threading.Thread(target=books._updater(book.id), args=(progress,))
    indexing.start()
    started.wait(2)
    edit = threading.Thread(
        target=books.update_character, args=(book.id, 1, CharacterDraft("Argan Purgon", "A hypochondriac.", "I am Argan."))
    )
    edit.start()
    edit.join(0.3)
    go.set()
    indexing.join(2)
    edit.join(2)

    saved = books.books.get(book.id)
    assert saved is not None
    assert saved.characters[0].name == "Argan Purgon"
    assert saved.index_done == 5


def test_a_renamed_character_loses_its_translated_name_and_keeps_its_look(tmp_path: Path) -> None:
    books = service(tmp_path)
    book = complete_book()
    words = {"fr": CharacterWords(name="Argan le malade", role="Malade")}
    book.scenery = Scenery(Landscape(), {1: CharacterLook("prune", words=words), 2: CharacterLook("rose", words=words)})
    books.books.save(book)

    books.update_character(book.id, 1, CharacterDraft("Argan", "A patient.", "I am Argan."))
    unchanged = books.books.get(book.id)
    books.update_character(book.id, 1, CharacterDraft("Argan Purgon", "A patient.", "I am Argan."))
    renamed = books.books.get(book.id)

    assert unchanged is not None and unchanged.scenery == book.scenery
    assert renamed is not None and renamed.scenery is not None
    assert renamed.scenery.looks[1] == CharacterLook("prune", words={"fr": CharacterWords(role="Malade")})
    assert renamed.scenery.looks[2] == book.scenery.looks[2]

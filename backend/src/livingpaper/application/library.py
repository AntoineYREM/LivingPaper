"""What the pages read of the books: the library, the examples, and whether an analysis was cut. Adding and deleting a book is
book_service.py."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from livingpaper.application.books import BookListing, BookLookup, BookRepository, ExampleCatalog
from livingpaper.application.passages import BookKey, BookShelf, PassageIndex, PassageIndexUnusableError
from livingpaper.domain.book import Book, BookId, BookStatus

# A running analysis that has not moved for this long is stuck: it can be retried.
INTERRUPTED_AFTER = timedelta(minutes=10)


class AnalysisQueue(Protocol):
    """The books waiting to be analyzed, one at a time, by a background task."""

    def is_queued(self, book_id: BookId, shelf: BookShelf = BookShelf.LIBRARY) -> bool:
        """True while the book waits for its turn or is being analyzed (or indexed) by this application."""
        ...

    def enqueue(self, book_id: BookId) -> bool:
        """Adds the book to the queue. False when it is already waiting or running."""
        ...

    def enqueue_indexing(self, book_id: BookId, shelf: BookShelf = BookShelf.LIBRARY) -> bool:
        """Adds the indexing of the passages of a book already analyzed, or of an example. False when the book is already waiting or
        running."""
        ...

    def enqueue_check(self, book_id: BookId) -> bool:
        """Adds the check of the vectors that came with the file of a book of the library. False when it is already queued."""
        ...

    def cancel(self, book_id: BookId) -> None:
        """Takes the book of the library out of the queue (an example is never deleted) and, when it is being analyzed, stops that
        analysis and waits until it has stopped, so nothing is written for a book that is about to be deleted."""
        ...


class AnalysisSteps(Protocol):
    """What an analysis keeps between its steps, so a retry resumes where it stopped."""

    def forget(self, book_id: BookId) -> None:
        """Deletes what an analysis of the book kept: the book is deleted, or replaced by another under the same address."""
        ...


def is_interrupted(book: Book, queue: AnalysisQueue, now: datetime) -> bool:
    """A book that says it is waiting or running but is not in the queue of this application was cut by a restart; a running one
    that has not moved for ten minutes is stuck. Either way it can be retried."""
    if book.status == BookStatus.WAITING:
        return not queue.is_queued(book.id)
    if book.status == BookStatus.RUNNING:
        updated = book.updated_at or book.sent_at
        return not queue.is_queued(book.id) or now - updated > INTERRUPTED_AFTER
    return False


class Library:
    def __init__(
        self,
        books: BookRepository,
        examples: ExampleCatalog,
        queue: AnalysisQueue,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        passages: PassageIndex | None = None,
    ) -> None:
        self.books = books
        self.examples = examples
        self.queue = queue
        self.clock = clock
        self.passages = passages

    def list(self) -> BookListing:
        return self.books.list()

    def list_examples(self) -> BookListing:
        return self.examples.list()

    def find(self, book_id: BookId) -> BookLookup | None:
        """A book of the library, or else an example. The library comes first; whatever a page does, an example stays read only."""
        book = self.books.get(book_id)
        if book is not None:
            return BookLookup(book, is_example=False)
        example = self.examples.get(book_id)
        return BookLookup(example, is_example=True) if example is not None else None

    def holds_passages(self, found: BookLookup) -> bool:
        """Whether the export of a book holds pieces of its text: its page then warns about it. An example holds the passages it is
        shipped with; a book of the library, those of data/rag.db."""
        if found.book.status != BookStatus.DONE:
            return False
        if found.is_example:
            return self.examples.count_passages(found.book.id) > 0
        if self.passages is None:
            return False
        try:
            return (
                self.passages.check() is None
                and self.passages.get_state(BookKey(BookShelf.LIBRARY, str(found.book.id))) is not None
            )
        except PassageIndexUnusableError:
            return False

    def is_interrupted(self, book: Book) -> bool:
        return is_interrupted(book, self.queue, self.clock())

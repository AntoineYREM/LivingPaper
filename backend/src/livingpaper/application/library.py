"""What the pages read of the books: the library, the examples, and whether an analysis was cut. Adding and deleting a book is
book_service.py."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from livingpaper.application.books import BookListing, BookLookup, BookRepository, ExampleCatalog
from livingpaper.domain.book import Book, BookId, BookStatus

# A running analysis that has not moved for this long is stuck: it can be retried.
INTERRUPTED_AFTER = timedelta(minutes=10)


class AnalysisQueue(Protocol):
    """The books waiting to be analyzed, one at a time, by a background task."""

    def is_queued(self, book_id: BookId) -> bool:
        """True while the book waits for its turn or is being analyzed by this application."""
        ...

    def enqueue(self, book_id: BookId) -> bool:
        """Adds the book to the queue. False when it is already waiting or running."""
        ...

    def cancel(self, book_id: BookId) -> None:
        """Takes the book out of the queue and, when it is being analyzed, stops that analysis and waits until it has stopped, so
        nothing is written for a book that is about to be deleted."""
        ...


class NoAnalysisQueue:
    """Until the analysis runs in this application (PAPER-122), no book is ever in its queue: a book sent waits, and its page says
    the analysis was interrupted, with Retry."""

    def is_queued(self, book_id: BookId) -> bool:
        return False

    def enqueue(self, book_id: BookId) -> bool:
        return False

    def cancel(self, book_id: BookId) -> None:
        return None


class Library:
    def __init__(
        self,
        books: BookRepository,
        examples: ExampleCatalog,
        queue: AnalysisQueue,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.books = books
        self.examples = examples
        self.queue = queue
        self.clock = clock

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
        shipped with; a book of the library, those of data/rag.db (PAPER-123)."""
        if found.book.status != BookStatus.DONE:
            return False
        return found.is_example and self.examples.count_passages(found.book.id) > 0

    def is_interrupted(self, book: Book) -> bool:
        """A book that says it is waiting or running but is not in the queue of this application was cut by a restart; a running one
        that has not moved for ten minutes is stuck. Either way it can be retried."""
        if book.status == BookStatus.WAITING:
            return not self.queue.is_queued(book.id)
        if book.status == BookStatus.RUNNING:
            updated = book.updated_at or book.sent_at
            return not self.queue.is_queued(book.id) or self.clock() - updated > INTERRUPTED_AFTER
        return False

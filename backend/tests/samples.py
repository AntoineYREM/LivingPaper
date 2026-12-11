"""Books to test with, shared by the tests of every layer."""

from datetime import UTC, datetime, timedelta

from livingpaper.application.passages import BookShelf
from livingpaper.domain.book import Book, BookId, BookStatus, Character
from livingpaper.web.config import DOTNET_WEB, REPOSITORY_ROOT

NOW = datetime(2026, 11, 27, 10, 15, 30, 123456, tzinfo=UTC)
EXAMPLES = REPOSITORY_ROOT / "examples"
DEFAULT_PROMPTS = DOTNET_WEB.parent / "LivingPaper.Persistence" / "prompts.default.json"


def new_book(sent_at: datetime = NOW, title: str = "Le Malade imaginaire") -> Book:
    return Book(BookId.new(), title, "malade.pdf", sent_at)


def complete_book() -> Book:
    book = new_book()
    book.summary = "France, 1673. A satirical comedy."
    book.status = BookStatus.DONE
    book.parts_done = book.parts_total = 3
    book.profiles_done = book.profiles_total = 2
    book.provider_name = "OpenAI"
    book.model = "gpt-5-nano"
    book.input_tokens = 1200
    book.cached_input_tokens = 200
    book.output_tokens = 800
    book.parts_skipped = 1
    book.started_at = NOW + timedelta(minutes=1)
    book.updated_at = NOW + timedelta(minutes=5)
    book.finished_at = NOW + timedelta(minutes=5)
    book.characters.append(Character(1, "Argan", "A hypochondriac.", "I am Argan, and I am ill."))
    book.characters.append(Character(2, "Toinette", "A sharp-tongued maid.", "I am Toinette."))
    return book


class FakeQueue:
    """The queue of the analysis, which only remembers what it was asked."""

    def __init__(self, *queued: BookId) -> None:
        self.queued = set(queued)
        self.enqueued: list[BookId] = []
        self.cancelled: list[BookId] = []
        self.indexing: list[BookId] = []
        self.checks: list[BookId] = []
        self.examples: set[BookId] = set()

    def is_queued(self, book_id: BookId, shelf: BookShelf = BookShelf.LIBRARY) -> bool:
        return book_id in (self.queued if shelf == BookShelf.LIBRARY else self.examples)

    def enqueue(self, book_id: BookId) -> bool:
        self.enqueued.append(book_id)
        self.queued.add(book_id)
        return True

    def enqueue_indexing(self, book_id: BookId, shelf: BookShelf = BookShelf.LIBRARY) -> bool:
        queued = self.queued if shelf == BookShelf.LIBRARY else self.examples
        if book_id in queued:
            return False
        self.indexing.append(book_id)
        queued.add(book_id)
        return True

    def enqueue_check(self, book_id: BookId) -> bool:
        if book_id in self.queued:
            return False
        self.checks.append(book_id)
        self.queued.add(book_id)
        return True

    def cancel(self, book_id: BookId) -> None:
        self.cancelled.append(book_id)
        self.queued.discard(book_id)

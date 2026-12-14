"""Where analyzed books are kept: the port, and what it gives back."""

from dataclasses import dataclass
from typing import Protocol

from livingpaper.application.passages import PassageSet
from livingpaper.domain.book import Book, BookId


@dataclass(frozen=True)
class UnreadableBook:
    """A stored book that could not be read. reason is a short technical text, never a passage of the book."""

    storage_name: str
    reason: str


@dataclass(frozen=True)
class BookListing:
    books: list[Book]
    unreadable: list[UnreadableBook]


class BookUnreadableError(Exception):
    def __init__(self, storage_name: str, reason: str) -> None:
        super().__init__(f"The book '{storage_name}' cannot be read: {reason}")
        self.storage_name = storage_name
        self.reason = reason


class BookRepository(Protocol):
    """The JSON adapter writes one file per book; another backend could replace it."""

    def save(self, book: Book) -> None:
        """Creates the book or replaces it entirely. Raises ValueError when a text is longer than allowed."""
        ...

    def get(self, book_id: BookId) -> Book | None:
        """None when there is no such book. Raises BookUnreadableError when the book exists but cannot be read."""
        ...

    def list(self) -> BookListing:
        """Every readable book, most recently sent first. A book that cannot be read is reported, it never fails the whole list."""
        ...

    def delete(self, book_id: BookId) -> bool:
        """Deletes the book and its intermediate analysis steps. False when there was no such book."""
        ...


@dataclass(frozen=True)
class BookLookup:
    """A book found for a page: one of the library, or an example (read only)."""

    book: Book
    is_example: bool


class ExampleCatalog(Protocol):
    """The example books shipped with the application: public-domain books already analyzed, readable without a key (the chat needs
    a model). Read only: nothing here can be changed or deleted from the interface. Each one is in the format of a book of the
    library (and of an export), and is checked like any book read from a file."""

    def list(self) -> BookListing:
        """The valid examples, by title, and the files left out with the reason. Read once and kept."""
        ...

    def get(self, book_id: BookId) -> Book | None: ...

    def count_passages(self, book_id: BookId) -> int:
        """How many passages the example is shipped with; 0 for none, or no such example."""
        ...

    def get_passages(self, book_id: BookId) -> PassageSet | None:
        """The passages of the example and their vectors, read from its file each time (they are large); None for none."""
        ...


# The largest file of an exported book accepted for import, with its passages and vectors: 30 MB. An example is read the same way.
MAX_IMPORT_BYTES = 30 * 1024 * 1024

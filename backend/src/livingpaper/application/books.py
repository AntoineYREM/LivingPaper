"""Where analyzed books are kept: the port, and what it gives back."""

from dataclasses import dataclass
from typing import Protocol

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

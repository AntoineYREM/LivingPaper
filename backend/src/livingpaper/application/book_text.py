"""What is read from a book file, and why a file is refused. The text of a book is never logged, exported or put in its JSON."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from livingpaper.domain.book import Book, BookId


@dataclass(frozen=True)
class BookText:
    """The title (None when the file gives none) and the text. In a PDF the pages are separated by a form feed ('\\f'), so the
    analysis can cut the book by real pages."""

    title: str | None
    text: str = field(repr=False)


class BookRejection(StrEnum):
    """Why a book was not accepted: a stable key the interface turns into a sentence."""

    # No file was sent, or it has no content.
    EMPTY = "Empty"
    # Larger than MAX_BOOK_BYTES.
    TOO_LARGE = "TooLarge"
    # Neither an EPUB nor a PDF, whatever its name says: the kind is read from the first bytes of the content.
    UNSUPPORTED = "Unsupported"
    # A PDF made of pictures of pages, with almost no text.
    SCANNED_PDF = "ScannedPdf"
    # A zip that is not a readable EPUB, or one that unpacks to far more than a book can hold (a "zip bomb").
    DAMAGED_EPUB = "DamagedEpub"
    # A PDF that is broken, encrypted or protected.
    DAMAGED_PDF = "DamagedPdf"
    # A readable file with no words in it.
    NO_TEXT = "NoText"
    # A book with the same title is already there: tick "Replace" to replace it.
    DUPLICATE = "Duplicate"


class BookReadError(Exception):
    """A book file cannot be read. The message holds nothing from the file."""

    def __init__(self, rejection: BookRejection) -> None:
        super().__init__(f"The book file was refused: {rejection.value}.")
        self.rejection = rejection


@dataclass(frozen=True)
class AddBookResult:
    """The book that was created, or why it was refused. replaced: an earlier book of the same title was replaced."""

    added: Book | None
    rejection: BookRejection | None = None
    replaced: bool = False


class BookTextExtractor(Protocol):
    def extract(self, content: bytes) -> BookText:
        """Raises BookReadError (Unsupported, ScannedPdf, DamagedEpub, DamagedPdf or NoText) when the file cannot be used."""
        ...


class BookTextStore(Protocol):
    """The text of a book sent and not analyzed yet, kept only until its analysis has finished."""

    def save(self, book_id: BookId, text: str) -> None: ...

    def read(self, book_id: BookId) -> str | None:
        """None when there is no text for this book."""
        ...

    def delete(self, book_id: BookId) -> None:
        """Nothing to do when there is no text."""
        ...

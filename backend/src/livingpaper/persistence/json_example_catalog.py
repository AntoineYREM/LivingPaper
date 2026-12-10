"""The examples: every *.json file of a directory (examples/ in the repository), each in the format of a book of the library.

A file is read like a file sent to be imported (it is untrusted: the schema, the sizes, the lengths of the texts, the passages and
the vectors are validated), with two more rules for an example: it is an analyzed book (status Done, at least one character), and
its identifier is not already used by another example. The name of the file is free (malade-imaginaire.json), unlike the files of
the library, which are named after their identifier. A file that does not follow the rules is left out and listed with the reason:
one bad example never hides the others.

The directory is read once, the first time it is needed. The passages are large: they are not kept, and read again from their file
when asked for."""

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

from livingpaper.application.books import MAX_IMPORT_BYTES, BookListing, UnreadableBook
from livingpaper.application.passages import PassageSet
from livingpaper.domain.book import Book, BookId, BookStatus
from livingpaper.persistence.atomic_file import read_bytes
from livingpaper.persistence.book_file import BookFileError, book_to_json, parse_book_file
from livingpaper.persistence.json_book_repository import MAX_FILE_BYTES, STEPS_SUFFIX
from livingpaper.persistence.passage_index_file import PassageIndexError, passage_set_from_index


class _RefusedError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class _Loaded:
    listing: BookListing
    # The file of each example that has passages, and how many.
    passages: dict[BookId, tuple[Path, int]] = field(default_factory=dict)


class JsonExampleCatalog:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._loaded: _Loaded | None = None
        self._lock = threading.Lock()

    def list(self) -> BookListing:
        return self._load().listing

    def get(self, book_id: BookId) -> Book | None:
        return next((book for book in self.list().books if book.id == book_id), None)

    def count_passages(self, book_id: BookId) -> int:
        kept = self._load().passages.get(book_id)
        return kept[1] if kept else 0

    def get_passages(self, book_id: BookId) -> PassageSet | None:
        kept = self._load().passages.get(book_id)
        return _read(kept[0])[1] if kept else None

    def _load(self) -> _Loaded:
        # Many pages may ask at once at start: the directory is still read only once.
        with self._lock:
            if self._loaded is None:
                self._loaded = _load(self.directory)
            return self._loaded


def _load(directory: Path) -> _Loaded:
    books: list[Book] = []
    unreadable: list[UnreadableBook] = []
    loaded = _Loaded(BookListing(books, unreadable))
    if not directory.is_dir():
        return loaded
    paths = sorted(
        (path for path in directory.glob("*.json") if path.is_file() and not path.name.endswith(STEPS_SUFFIX)),
        key=lambda path: path.name,
    )
    for path in paths:
        try:
            book, passages = _read(path)
        except _RefusedError as refused:
            unreadable.append(UnreadableBook(path.name, refused.reason))
            continue
        if any(other.id == book.id for other in books):
            unreadable.append(UnreadableBook(path.name, "another example has the same id"))
            continue
        books.append(book)
        if passages is not None:
            loaded.passages[book.id] = (path, len(passages.passages))
    books.sort(key=lambda book: book.title.upper())
    return loaded


def _read(path: Path) -> tuple[Book, PassageSet | None]:
    try:
        if path.stat().st_size > MAX_IMPORT_BYTES:
            raise _RefusedError("the file is too large")
        content = read_bytes(path)
    except OSError:
        raise _RefusedError("the file cannot be read") from None
    # The id of an example is the one written in the file: its name is free.
    try:
        raw = json.loads(content)
    except (ValueError, UnicodeDecodeError):
        raise _RefusedError("the file is not valid JSON for a book") from None
    if raw is None:
        raise _RefusedError("the file is empty")
    book_id = BookId.try_parse(raw.get("id")) if isinstance(raw, dict) else None
    if book_id is None:
        raise _RefusedError("the id in the file is not valid")
    try:
        parsed = parse_book_file(content, book_id)
    except BookFileError as error:
        raise _RefusedError(error.reason) from None
    # The book alone, passages and vectors left aside, is no larger than a book of the library may be.
    if len(book_to_json(parsed.book)) > MAX_FILE_BYTES:
        raise _RefusedError("the file is too large")
    book = parsed.book
    if book.status != BookStatus.DONE or not book.characters:
        raise _RefusedError("an example must be an analyzed book: status Done and at least one character")
    if parsed.passage_index is None:
        return book, None
    try:
        return book, passage_set_from_index(parsed.passage_index)
    except PassageIndexError as error:
        raise _RefusedError(f"wrong passages: {error.field}") from None

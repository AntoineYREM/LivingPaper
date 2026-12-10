"""One JSON file per book: {books}/{id}.json. Easy to read, copy, back up and export."""

from pathlib import Path

from livingpaper.application.books import BookListing, BookUnreadableError, UnreadableBook
from livingpaper.domain.book import Book, BookId
from livingpaper.persistence.atomic_file import delete_if_exists, read_bytes, write_atomically
from livingpaper.persistence.book_file import BookFileError, book_from_json, book_to_json

# A book with 50 characters of the largest size is under 200 KB. Anything much bigger is not a book of ours.
MAX_FILE_BYTES = 1_048_576
EXTENSION = ".json"
STEPS_SUFFIX = ".steps.json"


class JsonBookRepository:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def save(self, book: Book) -> None:
        violations = book.find_limit_violations()
        if violations:
            raise ValueError(f"The book has texts longer than allowed: {', '.join(violations)}.")
        write_atomically(self._path_of(book.id), book_to_json(book))

    def get(self, book_id: BookId) -> Book | None:
        path = self._path_of(book_id)
        if not path.is_file():
            return None
        return self._read(path, book_id)

    def list(self) -> BookListing:
        books: list[Book] = []
        unreadable: list[UnreadableBook] = []
        if not self.directory.is_dir():
            return BookListing(books, unreadable)
        for path in self.directory.glob(f"*{EXTENSION}"):
            if path.name.endswith(STEPS_SUFFIX):
                continue
            book_id = BookId.try_parse(path.name.removesuffix(EXTENSION))
            if book_id is None:
                continue
            try:
                books.append(self._read(path, book_id))
            except BookUnreadableError as error:
                unreadable.append(UnreadableBook(path.name, error.reason))
        books.sort(key=lambda book: book.sent_at, reverse=True)
        return BookListing(books, unreadable)

    def delete(self, book_id: BookId) -> bool:
        path = self._path_of(book_id)
        existed = path.is_file()
        delete_if_exists(path)
        delete_if_exists(self.directory / f"{book_id}{STEPS_SUFFIX}")
        return existed

    def _path_of(self, book_id: BookId) -> Path:
        return self.directory / f"{book_id}{EXTENSION}"

    @staticmethod
    def _read(path: Path, book_id: BookId) -> Book:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise BookUnreadableError(path.name, "the file is too large")
        try:
            return book_from_json(read_bytes(path), book_id)
        except BookFileError as error:
            raise BookUnreadableError(path.name, error.reason) from None

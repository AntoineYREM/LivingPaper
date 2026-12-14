"""The text of a book waiting for its analysis: {uploads}/{id}.txt, in UTF-8 (FileBookTextStore in .NET). The name is the id of the
book, a slug, so it can never hold a path. Nothing here is ever logged, exported or put in the JSON of a book."""

from pathlib import Path

from livingpaper.domain.book import BookId
from livingpaper.persistence.atomic_file import delete_if_exists, read_bytes, write_atomically


class FileBookTextStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def save(self, book_id: BookId, text: str) -> None:
        write_atomically(self._path_of(book_id), text.encode("utf-8"))

    def read(self, book_id: BookId) -> str | None:
        path = self._path_of(book_id)
        return read_bytes(path).decode("utf-8") if path.exists() else None

    def delete(self, book_id: BookId) -> None:
        delete_if_exists(self._path_of(book_id))

    def _path_of(self, book_id: BookId) -> Path:
        return self.directory / f"{book_id}.txt"

"""The file of an exported book (JsonBookArchive in .NET): the JSON of a book of the library, readable (indented, accents written as
they are), with its passages when it has some. Reading one is reading untrusted input: the same validation as for a book read from
the disk, with a reason for each kind of refusal."""

from livingpaper.application.book_archive import (
    MAX_IMPORT_BYTES,
    ArchivedBook,
    ArchiveParseResult,
    ExportOmission,
    ImportRejection,
)
from livingpaper.application.passages import PassageSet
from livingpaper.domain.book import Book
from livingpaper.persistence.book_file import ExportFileRefusedError, book_to_json, parse_export
from livingpaper.persistence.json_book_repository import MAX_FILE_BYTES
from livingpaper.persistence.passage_index_file import PassageIndexError, passage_index_from_set, passage_set_from_index

_REJECTIONS = {
    "notJson": ImportRejection.NOT_JSON,
    "newerVersion": ImportRejection.NEWER_VERSION,
    "unknownVersion": ImportRejection.UNKNOWN_VERSION,
    "tooLarge": ImportRejection.TOO_LARGE,
}


class JsonBookArchive:
    def __init__(self, max_bytes: int = MAX_IMPORT_BYTES, max_book_bytes: int = MAX_FILE_BYTES) -> None:
        """max_bytes: the largest file with its passages. max_book_bytes: the largest book, passages and vectors left aside."""
        self.max_bytes = max_bytes
        self.max_book_bytes = max_book_bytes

    def export(self, book: Book) -> bytes:
        return book_to_json(book)

    def export_with_passages(self, book: Book, passages: PassageSet) -> ArchivedBook:
        if not passages.passages:
            return ArchivedBook(book_to_json(book))
        with_vectors = passages.embedding_model is not None and len(passages.vectors) == len(passages.passages)
        content = book_to_json(book, passage_index_from_set(passages, with_vectors=with_vectors))
        if len(content) <= self.max_bytes:
            return ArchivedBook(content)
        if with_vectors:
            content = book_to_json(book, passage_index_from_set(passages, with_vectors=False))
            if len(content) <= self.max_bytes:
                return ArchivedBook(content, ExportOmission.VECTORS)
        return ArchivedBook(book_to_json(book), ExportOmission.PASSAGES)

    def parse(self, content: bytes) -> ArchiveParseResult:
        if not content:
            return ArchiveParseResult(None, ImportRejection.EMPTY)
        if len(content) > self.max_bytes:
            return ArchiveParseResult(None, ImportRejection.TOO_LARGE)
        try:
            parsed = parse_export(content, self.max_book_bytes)
        except ExportFileRefusedError as refusal:
            return ArchiveParseResult(None, _REJECTIONS.get(refusal.kind, ImportRejection.INVALID), refusal.detail)
        if parsed.passage_index is None:
            return ArchiveParseResult(parsed.book)
        try:
            passages = passage_set_from_index(parsed.passage_index)
        except PassageIndexError as error:
            return ArchiveParseResult(None, ImportRejection.INVALID, error.field)
        return ArchiveParseResult(parsed.book, passages=passages)

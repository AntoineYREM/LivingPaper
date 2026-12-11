"""The file of an exported book, as the use cases see it (IBookArchive in .NET): the same format as a book of the library and as an
example, with its passages when it has some. A port, so the use cases do not know the format."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from livingpaper.application.passages import PassageSet
from livingpaper.domain.book import Book

# The largest file of an exported book that is accepted for import, with its passages and vectors: 30 MB. The book itself stays
# within the limit of a book file read from the disk, which the archive checks.
MAX_IMPORT_BYTES = 30 * 1024 * 1024


class ImportRejection(StrEnum):
    """Why a file sent to be imported was refused. The interface turns each into a sentence."""

    EMPTY = "Empty"
    TOO_LARGE = "TooLarge"
    # Not JSON, or JSON whose values are not of the types of a book.
    NOT_JSON = "NotJson"
    # A schemaVersion this application does not know.
    UNKNOWN_VERSION = "UnknownVersion"
    # Exported by a newer LivingPaper.
    NEWER_VERSION = "NewerVersion"
    # A field missing or out of its limits, or a rule of a book broken. The detail names the field, never what is written in it.
    INVALID = "Invalid"
    # A valid book, but not an analyzed one.
    NOT_ANALYZED = "NotAnalyzed"
    # A book of the library has the same address or the same title: tick "Replace" to replace it.
    CONFLICT = "Conflict"


class ExportOmission(StrEnum):
    """What was left out of a file so that it can be imported."""

    NONE = "None"
    # The passages are there, to be indexed again by whoever imports them.
    VECTORS = "Vectors"
    # Even without vectors the file was too large: only the book is there.
    PASSAGES = "Passages"


@dataclass(frozen=True)
class ArchiveParseResult:
    """The book of a file, with its passages when it holds some, or why not."""

    book: Book | None
    rejection: ImportRejection | None = None
    detail: str | None = None
    passages: PassageSet | None = None


@dataclass(frozen=True)
class ArchivedBook:
    content: bytes
    omitted: ExportOmission = ExportOmission.NONE


class BookArchive(Protocol):
    def export(self, book: Book) -> bytes:
        """The file of an analyzed book, built from its fields one by one: no key, no setting, no path, no text of the book."""
        ...

    def export_with_passages(self, book: Book, passages: PassageSet) -> ArchivedBook:
        """The same file with the passages, which are pieces of the text, and their vectors. Too large to be imported, it leaves
        the vectors out, then the passages."""
        ...

    def parse(self, content: bytes) -> ArchiveParseResult:
        """Reads a file someone sent: untrusted, validated before anything is accepted. Never raises for a bad file."""
        ...


@dataclass(frozen=True)
class ExportFile:
    file_name: str
    content: bytes
    omitted: ExportOmission = ExportOmission.NONE


@dataclass(frozen=True)
class ExportDescription:
    """What the page of a book says of its export: whether it holds passages, and what it leaves out to fit."""

    has_passages: bool
    omitted: ExportOmission = ExportOmission.NONE


@dataclass(frozen=True)
class ImportBookResult:
    imported: Book | None
    rejection: ImportRejection | None = None
    detail: str | None = None
    conflict_titles: list[str] = field(default_factory=list)
    replaced: bool = False
    # The book was imported, its passages could not be kept (the index cannot be used here).
    passages_dropped: bool = False


class ExampleRejection(StrEnum):
    NOT_FOUND = "NotFound"
    # A book of the library already has the title of the example.
    DUPLICATE = "Duplicate"


@dataclass(frozen=True)
class AddExampleResult:
    added: Book | None
    rejection: ExampleRejection | None = None
    passages_dropped: bool = False

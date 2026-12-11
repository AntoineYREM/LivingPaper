"""Adding a book, deleting one, retrying its analysis, and finding again what a restart cut (BookService in .NET). The file and the
text of a book never go in a log."""

import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import PurePath

from livingpaper.application.analysis_options import AnalysisFailure
from livingpaper.application.book_indexer import BookIndexer
from livingpaper.application.book_text import AddBookResult, BookReadError, BookRejection, BookTextExtractor, BookTextStore
from livingpaper.application.books import BookRepository, ExampleCatalog
from livingpaper.application.library import AnalysisQueue, AnalysisSteps, is_interrupted
from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    PassageIndex,
    PassageIndexUnusableError,
    PassagesState,
    PassagesView,
)
from livingpaper.domain.book import Book, BookId, BookStatus, Character
from livingpaper.domain.character_validation import CharacterDraft, validate_character
from livingpaper.domain.errors import FieldError
from livingpaper.domain.limits import BookLimits, clip

# The largest book file accepted: 20 MB.
MAX_BOOK_BYTES = 20 * 1024 * 1024
# The title of a book whose file and sender give none.
UNTITLED_BOOK = "Untitled book"


class BookService:
    def __init__(
        self,
        books: BookRepository,
        texts: BookTextStore,
        extractor: BookTextExtractor,
        examples: ExampleCatalog,
        queue: AnalysisQueue,
        steps: AnalysisSteps | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        passages: PassageIndex | None = None,
        indexer: BookIndexer | None = None,
    ) -> None:
        self.books = books
        self.steps = steps
        self.passages = passages
        self.indexer = indexer
        self.texts = texts
        self.extractor = extractor
        self.examples = examples
        self.queue = queue
        self.clock = clock
        self._lock = threading.Lock()

    def add(self, content: bytes | None, file_name: str | None, title: str | None, replace: bool) -> AddBookResult:
        """content: the file, at most MAX_BOOK_BYTES + 1 bytes read. title: the one the user typed, else the one of the file, else
        the file name. replace: an earlier book of the same title is replaced instead of refusing the new one. Reading a big PDF
        takes the processor for a while: the caller runs this outside the loop that serves requests."""
        if not content:
            return AddBookResult(None, BookRejection.EMPTY)
        if len(content) > MAX_BOOK_BYTES:
            return AddBookResult(None, BookRejection.TOO_LARGE)
        try:
            read = self.extractor.extract(content)
        except BookReadError as error:
            return AddBookResult(None, error.rejection)

        safe_name = _clean_file_name(file_name)
        book_title = (
            _clean_title(title) or _clean_title(read.title) or _clean_title(_without_extension(safe_name)) or UNTITLED_BOOK
        )

        with self._lock:
            existing = [book for book in self.books.list().books if _same_title(book.title, book_title)]
            if existing and not replace:
                return AddBookResult(None, BookRejection.DUPLICATE)
            # The books that "Replace" deletes give their addresses back: a book analyzed again keeps its address.
            book = Book(self._new_id(book_title, (old.id for old in existing)), book_title, safe_name, self.clock())
            same_address = [old for old in existing if old.id == book.id]
            for old in same_address:
                # Same file names: the old book, its text and its steps must be gone before the new ones are written.
                self._delete(old.id)
            self.texts.save(book.id, read.text)
            try:
                self.books.save(book)
            except BaseException:
                # The text of a book that does not exist must not stay on the disk.
                self.texts.delete(book.id)
                raise
            # The new book is saved first: if something fails now, the user has two books instead of none.
            for old in existing:
                if old not in same_address:
                    self._delete(old.id)
            # The analysis starts by itself: there is no confirmation step.
            self.queue.enqueue(book.id)
            return AddBookResult(book, replaced=bool(existing))

    def delete(self, book_id: BookId) -> bool:
        """False when there was no such book (its text, if any is left, is deleted anyway)."""
        with self._lock:
            return self._delete(book_id)

    def retry(self, book_id: BookId) -> bool:
        """Analyzes again a book whose analysis failed or was cut. It resumes where it stopped. False when there is no such book,
        when its analysis did not stop, or when its text is gone (it must be sent again)."""
        with self._lock:
            book = self.books.get(book_id)
            if (
                book is None
                or not (book.status == BookStatus.FAILED or is_interrupted(book, self.queue, self.clock()))
                or self.texts.read(book_id) is None
            ):
                return False
            # A stuck analysis is stopped first, so it cannot write over the new one.
            self.queue.cancel(book_id)
            book.status = BookStatus.WAITING
            book.error_code = None
            book.error_detail = None
            book.finished_at = None
            book.updated_at = self.clock()
            self.books.save(book)
            self.queue.enqueue(book_id)
            return True

    def recover(self) -> None:
        """At start: a book that was running was cut by the stop of the application (it can be retried), and the books that were
        waiting are queued again, the oldest first."""
        with self._lock:
            listed = self.books.list().books
            for book in listed:
                if book.status == BookStatus.RUNNING:
                    book.status = BookStatus.FAILED
                    book.error_code = str(AnalysisFailure.INTERRUPTED)
                    book.error_detail = "The application stopped while the book was being analyzed."
                    book.updated_at = self.clock()
                    self.books.save(book)
            for book in sorted((book for book in listed if book.status == BookStatus.WAITING), key=lambda book: book.sent_at):
                self.queue.enqueue(book.id)

    # ---- The characters ----

    def update_character(self, book_id: BookId, position: int, draft: CharacterDraft) -> "UpdateCharacterResult":
        """Changes a character sheet. The chat always uses the texts saved here."""
        with self._lock:
            book = self.books.get(book_id)
            index = next((i for i, character in enumerate(book.characters) if character.position == position), -1) if book else -1
            if book is None or index < 0:
                return UpdateCharacterResult(CharacterUpdateOutcome.NOT_FOUND)
            if book.status != BookStatus.DONE:
                return UpdateCharacterResult(CharacterUpdateOutcome.NOT_EDITABLE)
            others = [character.name for character in book.characters if character.position != position]
            errors = validate_character(draft, others)
            if errors:
                return UpdateCharacterResult(CharacterUpdateOutcome.INVALID, errors)
            normalized = draft.normalized()
            changed = replace(
                book.characters[index],
                name=normalized.name or "",
                short_description=normalized.short_description or "",
                chat_profile=normalized.chat_profile or "",
            )
            book.characters[index] = changed
            self.books.save(book)
            return UpdateCharacterResult(CharacterUpdateOutcome.SAVED, character=changed)

    # ---- The passages ----

    def describe_passages(self, book: Book) -> PassagesView | None:
        """What the page of a book of the library says about its passages; None when there is nothing to say."""
        if self.indexer is None or book.status != BookStatus.DONE:
            return None
        return self.indexer.describe(book, _library(book.id), self.queue.is_queued(book.id))

    def reindex(self, book_id: BookId) -> bool:
        """Asks for the vectors of the passages of a book: after a failure, because another model was chosen, or because those that
        came with its file are not checked. False when there is nothing to do: no such book, no passages, vectors already up to
        date, or the book already in the queue."""
        with self._lock:
            book = self.books.get(book_id)
            view = None if book is None else self.describe_passages(book)
            if book is None or view is None or view.state not in _CAN_BE_INDEXED:
                return False
            # What the page shows while the book waits. Vectors to be checked count nothing: the check comes first.
            book.index_error_code = None
            book.index_done, book.index_total = 0, 0 if view.state == PassagesState.UNCHECKED else view.passages
            self.books.save(book)
            return self.queue.enqueue_indexing(book_id)

    async def index(self, book_id: BookId) -> None:
        """The indexing asked by reindex, run by the background worker. The book stays done meanwhile: it can be read and its
        characters chatted with."""
        book = self.books.get(book_id)
        if self.indexer is None or book is None or book.status != BookStatus.DONE:
            return

        def update(change: Callable[[Book], None]) -> None:
            # The book as it is now, so that a change made meanwhile is not written over.
            current = self.books.get(book_id)
            if current is not None:
                change(current)
                self.books.save(current)

        await self.indexer.index_passages(_library(book_id), update)

    def _delete(self, book_id: BookId) -> bool:
        # The analysis of the book, if one is running, is stopped and awaited first: it would write the book again. What it kept
        # between its steps goes with the book, or a new book sent under the same address would resume from the notes of the old
        # one. Its passages go with it.
        self.queue.cancel(book_id)
        if self.steps is not None:
            self.steps.forget(book_id)
        existed = self.books.delete(book_id)
        self.texts.delete(book_id)
        self._delete_passages(book_id)
        return existed

    def _delete_passages(self, book_id: BookId) -> None:
        """The passages of a book go with it. An index that cannot be used does not keep the book from being deleted; the analysis
        of a book removes what may have stayed under its address."""
        if self.passages is None:
            return
        try:
            if self.passages.check() is None:
                self.passages.delete(_library(book_id))
        except PassageIndexUnusableError:
            pass

    def _new_id(self, title: str, give_back: Iterable[BookId]) -> BookId:
        """The slug of the title, with a number when a book of the library or an example already has it. The addresses in give_back
        belong to books about to be deleted: they count as free."""
        listing = self.books.list()
        taken = {str(book.id) for book in listing.books}
        # A file that cannot be read still holds its name: a new book must not overwrite it.
        taken |= {PurePath(file.storage_name).stem for file in listing.unreadable}
        taken |= {str(book.id) for book in self.examples.list().books}
        taken -= {str(book_id) for book_id in give_back}
        return BookId.from_title(title, lambda slug: slug in taken)


class CharacterUpdateOutcome(StrEnum):
    SAVED = "Saved"
    # The texts are not acceptable: see the errors. Nothing was changed.
    INVALID = "Invalid"
    # No such book, or no such character in it.
    NOT_FOUND = "NotFound"
    # The analysis of the book is not done: its sheets do not exist yet, or are about to be written.
    NOT_EDITABLE = "NotEditable"


@dataclass(frozen=True)
class UpdateCharacterResult:
    """The sheet as saved, or the errors by form field (never the text typed)."""

    outcome: CharacterUpdateOutcome
    errors: list[FieldError] = field(default_factory=list)
    character: Character | None = None


_CAN_BE_INDEXED = (PassagesState.NOT_INDEXED, PassagesState.OUTDATED, PassagesState.UNCHECKED)


def _library(book_id: BookId) -> BookKey:
    return BookKey(BookShelf.LIBRARY, str(book_id))


def _normalize(text: str | None) -> str:
    """Control characters become spaces and runs of spaces become one; a line break in a title would break a page."""
    return " ".join("".join(" " if _is_control(character) else character for character in text or "").split())


def _is_control(character: str) -> bool:
    return ord(character) < 0x20 or 0x7F <= ord(character) <= 0x9F


def _same_title(first: str, second: str) -> bool:
    return _upper(_normalize(first)) == _upper(_normalize(second))


def _upper(text: str) -> str:
    """Letter by letter, as .NET compares while ignoring the case: "ß" stays one letter."""
    return "".join(upper if len(upper := character.upper()) == 1 else character for character in text)


def _clean_title(title: str | None) -> str | None:
    cleaned = _normalize(title)
    return clip(cleaned, BookLimits.TITLE) if cleaned else None


def _clean_file_name(file_name: str | None) -> str:
    """Only the name: a browser may send a whole path ("C:\\fakepath\\book.epub"), and a path must never go further. Control
    characters are removed."""
    name = file_name or ""
    name = name[max(name.rfind("/"), name.rfind("\\")) + 1 :]
    name = "".join(character for character in name if not _is_control(character)).strip()
    return clip(name, BookLimits.FILE_NAME)


def _without_extension(file_name: str) -> str:
    """The name without what follows its last dot, as .NET's Path.GetFileNameWithoutExtension: ".epub" gives nothing."""
    dot = file_name.rfind(".")
    return file_name[:dot] if dot >= 0 else file_name

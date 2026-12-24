"""Adding a book, deleting one, retrying its analysis, and finding again what a restart cut (BookService in .NET). The file and the
text of a book never go in a log."""

import asyncio
import contextlib
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import PurePath

from livingpaper.application.analysis_options import AnalysisFailure
from livingpaper.application.book_archive import (
    MAX_IMPORT_BYTES,
    AddExampleResult,
    BookArchive,
    ExampleRejection,
    ExportDescription,
    ExportFile,
    ExportOmission,
    ImportBookResult,
    ImportRejection,
)
from livingpaper.application.book_import import (
    check_imported,
    cleaned_copy,
    copy_of_example,
    export_file_name,
    is_control,
    normalize,
)
from livingpaper.application.book_indexer import BookIndexer
from livingpaper.application.book_text import AddBookResult, BookReadError, BookRejection, BookTextExtractor, BookTextStore
from livingpaper.application.books import BookRepository, ExampleCatalog
from livingpaper.application.library import AnalysisQueue, AnalysisSteps, is_interrupted
from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    IndexFailure,
    PassageIndex,
    PassageIndexState,
    PassageIndexUnusableError,
    PassageSet,
    PassagesState,
    PassagesView,
)
from livingpaper.domain.book import Book, BookId, BookStatus, BookTexts, Character
from livingpaper.domain.character_validation import CharacterDraft, validate_character
from livingpaper.domain.errors import FieldError
from livingpaper.domain.limits import BookLimits, clip
from livingpaper.domain.scenery import Scenery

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
        archive: BookArchive | None = None,
    ) -> None:
        self.books = books
        self.archive = archive
        # What is known of the indexing of each example, which is never changed itself. Lost at a restart, as the queue is.
        self._example_indexing: dict[BookId, Book] = {}
        # What the export of a big book leaves out, found by building its file: kept until the book or its passages change.
        self._export_omissions: dict[BookId, tuple[object, ExportOmission]] = {}
        self.steps = steps
        self.passages = passages
        self.indexer = indexer
        self.texts = texts
        self.extractor = extractor
        self.examples = examples
        self.queue = queue
        self.clock = clock
        self._lock = threading.Lock()
        # Around each read, change and write of a book that is done, by a page or by the background worker. Held for that only,
        # never while waiting for the queue: the worker takes it on the loop, and _lock may wait for the loop (queue.cancel).
        self._write_lock = threading.Lock()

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
        with self._lock, self._write_lock:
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
            if changed.short_description != book.characters[index].short_description:
                book.forget_description(position)
            if changed.name != book.characters[index].name and book.scenery is not None:
                book.scenery = book.scenery.without_name(position)
            book.characters[index] = changed
            self.books.save(book)
            return UpdateCharacterResult(CharacterUpdateOutcome.SAVED, character=changed)

    def save_translation(self, source: Book, language: str, texts: BookTexts) -> bool:
        """Keeps the texts of a book in another language. False when the book is gone, or its English texts changed meanwhile."""
        with self._lock, self._write_lock:
            book = self.books.get(source.id)
            if book is None or book.status != BookStatus.DONE or _english(book) != _english(source):
                return False
            book.translations = {**book.translations, language: texts}
            self.books.save(book)
            return True

    def save_scenery(self, source: Book, scenery: Scenery) -> bool:
        """Keeps the scenery chosen for a book. False when the book is gone, or its characters changed meanwhile."""
        with self._lock, self._write_lock:
            book = self.books.get(source.id)
            if book is None or book.status != BookStatus.DONE or _names(book) != _names(source):
                return False
            book.scenery = scenery
            self.books.save(book)
            return True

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
        if self.books.get(book_id) is None:
            example = self.examples.get(book_id)
            return self._reindex_example(example) if example is not None else False
        with self._lock, self._write_lock:
            book = self.books.get(book_id)
            view = None if book is None else self.describe_passages(book)
            if book is None or view is None or view.state not in _CAN_BE_INDEXED:
                return False
            # What the page shows while the book waits. Vectors to be checked count nothing: the check comes first.
            book.index_error_code = None
            book.index_done, book.index_total = 0, 0 if view.state == PassagesState.UNCHECKED else view.passages
            self.books.save(book)
            return self.queue.enqueue_indexing(book_id)

    def _reindex_example(self, example: Book) -> bool:
        view = self.describe_example_passages(example)
        if view is None or view.state not in _CAN_BE_INDEXED:
            return False
        progress = self._example_progress(example)
        progress.index_error_code = None
        progress.index_done, progress.index_total = 0, 0 if view.state == PassagesState.UNCHECKED else view.passages
        return self.queue.enqueue_indexing(example.id, BookShelf.EXAMPLES)

    async def index(self, book_id: BookId) -> None:
        """The indexing asked by reindex, run by the background worker. The book stays done meanwhile: it can be read and its
        characters chatted with."""
        book = self.books.get(book_id)
        if self.indexer is None or book is None or book.status != BookStatus.DONE:
            return
        await self.indexer.index_passages(_library(book_id), self._updater(book_id))

    # ---- The examples, the export and the import ----

    def add_example(self, example_id: BookId) -> AddExampleResult:
        """Copies an example into the library under a new address: a book that is done, with its sheets, which can then be edited.
        Refused when a book of the library has the same title: nothing is replaced behind the user's back."""
        example = self.examples.get(example_id)
        if example is None:
            return AddExampleResult(None, ExampleRejection.NOT_FOUND)
        with self._lock:
            if any(_same_title(book.title, example.title) for book in self.books.list().books):
                return AddExampleResult(None, ExampleRejection.DUPLICATE)
            copy = copy_of_example(example, self._new_id(example.title, ()), self.clock())
            self.books.save(copy)
            passages, checked = self._passages_to_copy(example_id)
            kept = self._keep_passages(copy.id, passages, checked)
            return AddExampleResult(copy, passages_dropped=not kept)

    def export(self, book_id: BookId) -> ExportFile | None:
        """The file of an analyzed book, from the library or among the examples, for the user to download. None when there is no
        such book or its analysis is not done."""
        archive = self._archive()
        found = self._find(book_id)
        if found is None or found[0].status != BookStatus.DONE:
            return None
        book, is_example = found
        name = export_file_name(book.title)
        passages = self.examples.get_passages(book_id) if is_example else self._indexed_passages(_library(book_id))
        if passages is None:
            return ExportFile(name, archive.export(book))
        archived = archive.export_with_passages(book, passages)
        return ExportFile(name, archived.content, archived.omitted)

    def describe_export(self, book_id: BookId) -> ExportDescription:
        """Whether the export of a book holds pieces of its text, and what it leaves out so that it can be imported. Only a book
        that may not fit has its file built to know."""
        found = self._find(book_id)
        if found is None or found[0].status != BookStatus.DONE:
            return ExportDescription(False)
        if found[1]:
            return ExportDescription(self.examples.count_passages(book_id) > 0)
        state = self._library_state(book_id)
        if state is None:
            return ExportDescription(False)
        # About 8,000 bytes of text and scenes a passage at most in practice, and less than 6 for each number of a vector.
        if state.passages * (8000 + state.vector_size * 6) <= _EXPORT_TO_CHECK_BYTES:
            return ExportDescription(True)
        signature = (found[0].updated_at, state)
        known = self._export_omissions.get(book_id)
        if known is not None and known[0] == signature:
            return ExportDescription(True, known[1])
        exported = self.export(book_id)
        omitted = exported.omitted if exported else ExportOmission.NONE
        self._export_omissions[book_id] = (signature, omitted)
        return ExportDescription(True, omitted)

    def import_book(self, content: bytes | None, replace: bool) -> ImportBookResult:
        """Adds the book of an exported file to the library. The file is untrusted input: at most MAX_IMPORT_BYTES + 1 bytes read,
        validated by the archive (schema, sizes, lengths), then by the rules of a book, before anything is kept. A book of the
        library with the same address or title is replaced only when replace is true. The address of the file is kept when it is
        free, so importing a file again updates the same book; one that an example has gets the address of its title."""
        archive = self._archive()
        if not content:
            return ImportBookResult(None, ImportRejection.EMPTY)
        if len(content) > MAX_IMPORT_BYTES:
            return ImportBookResult(None, ImportRejection.TOO_LARGE)
        parsed = archive.parse(content)
        if parsed.book is None:
            return ImportBookResult(None, parsed.rejection or ImportRejection.INVALID, parsed.detail)
        problem = check_imported(parsed.book)
        if problem is not None:
            analyzed, detail = problem
            return ImportBookResult(None, ImportRejection.INVALID if analyzed else ImportRejection.NOT_ANALYZED, detail)
        source = parsed.book
        with self._lock:
            conflicts = [
                book for book in self.books.list().books if book.id == source.id or _same_title(book.title, source.title)
            ]
            if conflicts and not replace:
                return ImportBookResult(None, ImportRejection.CONFLICT, conflict_titles=[book.title for book in conflicts])
            is_example_id = self.examples.get(source.id) is not None
            book_id = (
                self._new_id(source.title, (book.id for book in conflicts))
                if source.id.is_old_identifier or is_example_id
                else source.id
            )
            imported = cleaned_copy(source, book_id, _clean_file_name(source.file_name))
            for conflict in conflicts:
                self._delete(conflict.id)
            self.books.save(imported)
            kept = self._keep_passages(imported.id, parsed.passages, checked=False)
            return ImportBookResult(imported, replaced=bool(conflicts), passages_dropped=not kept)

    def describe_example_passages(self, example: Book) -> PassagesView | None:
        """What the page of an example says about its passages; None when there is nothing to say."""
        if self.indexer is None:
            return None
        count = self.examples.count_passages(example.id)
        if count == 0:
            return None
        queued = self.queue.is_queued(example.id, BookShelf.EXAMPLES)
        return self.indexer.describe_example(self._example_progress(example), _example(example.id), count, queued)

    async def index_example(self, example_id: BookId) -> None:
        """The indexing of an example asked by reindex, run by the background worker: its passages are put in the index with the
        vectors they are shipped with, which serve when they are those of the model chosen."""
        example = self.examples.get(example_id)
        if self.indexer is None or self.passages is None or example is None:
            return
        progress = self._example_progress(example)
        key = _example(example_id)
        try:
            if await asyncio.to_thread(self.passages.get_state, key) is None:
                shipped = self.examples.get_passages(example_id)
                if shipped is None:
                    return
                await asyncio.to_thread(self.passages.save_passages, key, shipped.passages)
                await asyncio.to_thread(self._save_vectors, key, shipped, False)
        except PassageIndexUnusableError:
            progress.index_error_code = str(IndexFailure.INDEX_UNUSABLE)
            return
        await self.indexer.index_passages(key, lambda change: change(progress))

    async def check_vectors(self, book_id: BookId) -> None:
        """Checks the vectors that came with the file of a book of the library, run by the background worker."""
        book = self.books.get(book_id)
        if self.indexer is None or book is None or book.status != BookStatus.DONE:
            return
        await self.indexer.check(_library(book_id), self._updater(book_id))

    def _find(self, book_id: BookId) -> tuple[Book, bool] | None:
        book = self.books.get(book_id)
        if book is not None:
            return book, False
        example = self.examples.get(book_id)
        return (example, True) if example is not None else None

    def _archive(self) -> BookArchive:
        if self.archive is None:
            raise RuntimeError("No archive is configured: books cannot be exported or imported.")
        return self.archive

    def _example_progress(self, example: Book) -> Book:
        with self._lock:
            return self._example_indexing.setdefault(example.id, Book(example.id, example.title, example.file_name, self.clock()))

    def _indexed_passages(self, key: BookKey) -> PassageSet | None:
        """None when the book has none to give: an index that cannot be used does not keep a book from being exported."""
        if self.passages is None:
            return None
        try:
            if self.passages.check() is not None:
                return None
            kept = self.passages.get_passages(key)
            if not kept:
                return None
            state = self.passages.get_state(key)
            vectors = self.passages.get_vectors(key)
        except PassageIndexUnusableError:
            return None
        if state is not None and state.embedding_model is not None and len(vectors) == len(kept):
            return PassageSet(tuple(kept), state.embedding_model, tuple(vectors))
        return PassageSet(tuple(kept))

    def _library_state(self, book_id: BookId) -> PassageIndexState | None:
        if self.passages is None:
            return None
        try:
            return None if self.passages.check() is not None else self.passages.get_state(_library(book_id))
        except PassageIndexUnusableError:
            return None

    def _passages_to_copy(self, example_id: BookId) -> tuple[PassageSet | None, bool]:
        """What a copy of an example takes: the vectors of its index when it has been indexed and checked here, else those it is
        shipped with, which are still to be checked."""
        if self.examples.count_passages(example_id) == 0:
            return None, False
        key = _example(example_id)
        indexed = self._indexed_passages(key)
        if indexed is not None and indexed.embedding_model is not None:
            try:
                state = self.passages.get_state(key) if self.passages is not None else None
            except PassageIndexUnusableError:
                state = None
            if state is not None and not state.unchecked:
                return indexed, True
        return self.examples.get_passages(example_id), False

    def _keep_passages(self, book_id: BookId, passages: PassageSet | None, checked: bool) -> bool:
        """Keeps the passages that came with a book just added to the library, or removes those left under its address when it
        came with none. False when they could not be kept: the book is there all the same."""
        if passages is None:
            self._delete_passages(book_id)
            return True
        if self.passages is None:
            return False
        key = _library(book_id)
        try:
            if self.passages.check() is not None:
                return False
            self.passages.save_passages(key, passages.passages)
        except PassageIndexUnusableError:
            return False
        self._save_vectors(key, passages, checked)
        if passages.embedding_model is not None and not checked:
            # Whether they are those of the model chosen here is found out in the background.
            self.queue.enqueue_check(book_id)
        return True

    def _save_vectors(self, key: BookKey, passages: PassageSet, checked: bool) -> None:
        """Vectors that cannot be saved are only lost: the passages are there to be indexed."""
        if passages.embedding_model is None or self.passages is None:
            return
        with contextlib.suppress(PassageIndexUnusableError, ValueError):
            self.passages.save_vectors(key, passages.embedding_model, passages.vectors, checked=checked)

    def _updater(self, book_id: BookId) -> Callable[[Callable[[Book], None]], None]:
        def update(change: Callable[[Book], None]) -> None:
            # The book as it is now, so that a change made meanwhile is not written over, and none is made while it is written.
            with self._write_lock:
                current = self.books.get(book_id)
                if current is not None:
                    change(current)
                    self.books.save(current)

        return update

    def _delete(self, book_id: BookId) -> bool:
        # The analysis of the book, if one is running, is stopped and awaited first: it would write the book again. What it kept
        # between its steps goes with the book, or a new book sent under the same address would resume from the notes of the old
        # one. Its passages go with it.
        self.queue.cancel(book_id)
        self._export_omissions.pop(book_id, None)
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


def _example(book_id: BookId) -> BookKey:
    return BookKey(BookShelf.EXAMPLES, str(book_id))


# Above this estimate of its passages and vectors, a file is built to know whether the export will leave some out.
_EXPORT_TO_CHECK_BYTES = MAX_IMPORT_BYTES // 2


def _same_title(first: str, second: str) -> bool:
    return _upper(normalize(first)) == _upper(normalize(second))


def _upper(text: str) -> str:
    """Letter by letter, as .NET compares while ignoring the case: "ß" stays one letter."""
    return "".join(upper if len(upper := character.upper()) == 1 else character for character in text)


def _clean_title(title: str | None) -> str | None:
    cleaned = normalize(title)
    return clip(cleaned, BookLimits.TITLE) if cleaned else None


def _clean_file_name(file_name: str | None) -> str:
    """Only the name: a browser may send a whole path ("C:\\fakepath\\book.epub"), and a path must never go further. Control
    characters are removed."""
    name = file_name or ""
    name = name[max(name.rfind("/"), name.rfind("\\")) + 1 :]
    name = "".join(character for character in name if not is_control(character)).strip()
    return clip(name, BookLimits.FILE_NAME)


def _without_extension(file_name: str) -> str:
    """The name without what follows its last dot, as .NET's Path.GetFileNameWithoutExtension: ".epub" gives nothing."""
    dot = file_name.rfind(".")
    return file_name[:dot] if dot >= 0 else file_name


def _names(book: Book) -> list[tuple[int, str]]:
    return [(character.position, character.name) for character in book.characters]


def _english(book: Book) -> tuple[object, ...]:
    return book.summary, [(character.position, character.short_description) for character in book.characters]

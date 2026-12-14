"""Exporting a book, importing one and copying an example into the library (the .NET BookServiceTests of PAPER-12 and PAPER-11, and
the passages of PAPER-89), with the real JSON storage and archive, the real examples and the index in memory."""

import asyncio
import json
from array import array
from pathlib import Path

import pytest

from livingpaper.application import book_service
from livingpaper.application.book_archive import (
    MAX_IMPORT_BYTES,
    ArchivedBook,
    ExampleRejection,
    ExportOmission,
    ImportRejection,
)
from livingpaper.application.book_indexer import BookIndexer
from livingpaper.application.book_service import BookService
from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    IndexFailure,
    PassageIndexProblem,
    PassageSet,
    PassagesState,
    StoredPassage,
)
from livingpaper.domain.book import Book, BookId, BookStatus, Character
from livingpaper.persistence.file_book_text_store import FileBookTextStore
from livingpaper.persistence.json_book_archive import JsonBookArchive
from livingpaper.persistence.json_book_repository import JsonBookRepository
from livingpaper.persistence.json_example_catalog import JsonExampleCatalog
from tests.analysis_fakes import EMBEDDING, ChosenModel, FakeEmbeddings, MemoryPassageIndex, vector_of
from tests.application.test_book_service import Reader
from tests.samples import EXAMPLES, NOW, FakeQueue, complete_book

CYRANO = BookId.parse("cyrano-de-bergerac")
PASSAGES = tuple(StoredPassage(number, f"Passage {number}.", ()) for number in range(1, 4))


class Bench:
    def __init__(self, tmp_path: Path, with_index: bool = True) -> None:
        self.queue = FakeQueue()
        self.passages = MemoryPassageIndex()
        self.embeddings = FakeEmbeddings()
        indexer = BookIndexer(self.passages, ChosenModel(embedding=EMBEDDING), self.embeddings) if with_index else None
        self.service = BookService(
            JsonBookRepository(tmp_path / "books"),
            FileBookTextStore(tmp_path / "uploads"),
            Reader(),
            JsonExampleCatalog(EXAMPLES),
            self.queue,
            clock=lambda: NOW,
            passages=self.passages if with_index else None,
            indexer=indexer,
            archive=JsonBookArchive(),
        )

    def stored(self, book: Book) -> Book:
        self.service.books.save(book)
        return book


def malade(slug: str = "le-malade-imaginaire") -> Book:
    book = complete_book()
    book.id = BookId.parse(slug)
    return book


def exported(book: Book, passages: PassageSet | None = None) -> bytes:
    archive = JsonBookArchive()
    return archive.export(book) if passages is None else archive.export_with_passages(book, passages).content


def library(book_id: BookId) -> BookKey:
    return BookKey(BookShelf.LIBRARY, str(book_id))


# ---- Import ----


def test_an_exported_book_is_imported_under_its_own_address(tmp_path: Path) -> None:
    bench = Bench(tmp_path)

    result = bench.service.import_book(exported(malade()), replace=False)

    assert result.imported is not None and str(result.imported.id) == "le-malade-imaginaire"
    saved = bench.service.books.get(result.imported.id)
    assert saved is not None and saved.status == BookStatus.DONE and len(saved.characters) == 2
    assert not result.replaced and not result.passages_dropped


def test_a_book_with_the_same_title_or_address_is_replaced_only_when_asked(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    first = bench.service.import_book(exported(malade()), replace=False).imported
    assert first is not None

    refused = bench.service.import_book(exported(malade()), replace=False)
    replaced = bench.service.import_book(exported(malade()), replace=True)

    assert refused.rejection == ImportRejection.CONFLICT and refused.conflict_titles == [first.title]
    assert replaced.imported is not None and replaced.replaced and replaced.imported.id == first.id
    assert len(bench.service.books.list().books) == 1


def test_a_file_from_before_the_slugs_or_with_the_address_of_an_example_gets_the_address_of_its_title(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    old = complete_book()  # 32 hexadecimal characters
    example_address = malade("cyrano-de-bergerac")
    example_address.title = "Another title"

    from_old = bench.service.import_book(exported(old), replace=False).imported
    from_example = bench.service.import_book(exported(example_address), replace=False).imported

    assert from_old is not None and str(from_old.id) == "le-malade-imaginaire"
    assert from_example is not None and str(from_example.id) == "another-title"


def test_a_book_that_is_not_analyzed_is_refused(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    waiting = malade()
    waiting.status = BookStatus.WAITING
    no_characters = malade()
    no_characters.characters.clear()

    for book in (waiting, no_characters):
        assert bench.service.import_book(exported(book), replace=False).rejection == ImportRejection.NOT_ANALYZED


def test_the_rules_of_a_book_are_checked_and_the_field_named(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    control = malade()
    control.title = "Le Malade\u0007"
    same_position = malade()
    same_position.characters.append(Character(1, "Béralde", "A brother.", "I am Béralde."))
    empty_name = malade()
    empty_name.characters[1] = Character(2, " ", "A maid.", "I am Toinette.")
    bell_in_summary = malade()
    bell_in_summary.summary = "France\u0007"

    details = [bench.service.import_book(exported(book), replace=False) for book in (control, same_position, empty_name)]
    summary = bench.service.import_book(exported(bell_in_summary), replace=False)

    assert [(result.rejection, result.detail) for result in details] == [
        (ImportRejection.INVALID, "title"),
        (ImportRejection.INVALID, "characters: two have the same position"),
        (ImportRejection.INVALID, "characters[1].name: required"),
    ]
    assert (summary.rejection, summary.detail) == (ImportRejection.INVALID, "summary")
    assert bench.service.books.list().books == []


def test_an_empty_or_too_large_file_is_refused(tmp_path: Path) -> None:
    bench = Bench(tmp_path)

    assert bench.service.import_book(None, replace=False).rejection == ImportRejection.EMPTY
    assert bench.service.import_book(b" " * (MAX_IMPORT_BYTES + 1), replace=False).rejection == ImportRejection.TOO_LARGE
    assert bench.service.import_book(b"{", replace=False).rejection == ImportRejection.NOT_JSON


def test_the_imported_book_is_cleaned_like_a_saved_sheet_and_keeps_no_trace_of_an_analysis(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    book = malade()
    book.file_name = "C:\\fakepath\\malade.pdf"
    book.characters[0] = Character(1, "  Argan ", " A hypochondriac. ", "I am Argan.\r\nI am ill.  ")
    book.index_error_code = "KeyRefused"
    book.error_detail = "old"

    imported = bench.service.import_book(exported(book), replace=False).imported

    assert imported is not None and imported.file_name == "malade.pdf"
    assert imported.characters[0] == Character(1, "Argan", "A hypochondriac.", "I am Argan.\nI am ill.")
    assert (imported.index_error_code, imported.error_detail) == (None, None)


def test_imported_passages_are_kept_and_their_vectors_checked_in_the_background(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    vectors = PassageSet(PASSAGES, "bge-m3", tuple(_floats(vector_of(passage.text)) for passage in PASSAGES))

    imported = bench.service.import_book(exported(malade(), vectors), replace=False).imported

    assert imported is not None
    state = bench.passages.get_state(library(imported.id))
    assert state is not None and (state.passages, state.embedding_model, state.unchecked) == (3, "bge-m3", True)
    assert bench.queue.checks == [imported.id]
    view = bench.service.describe_passages(imported)
    assert view is not None and view.state == PassagesState.CHECKING

    asyncio.run(bench.service.check_vectors(imported.id))
    checked = bench.passages.get_state(library(imported.id))
    assert checked is not None and not checked.unchecked


def test_imported_vectors_of_another_model_are_left_unchecked_and_the_page_says_so(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.embeddings.turned = True
    vectors = PassageSet(PASSAGES, "bge-m3", tuple(_floats(vector_of(passage.text)) for passage in PASSAGES))
    imported = bench.service.import_book(exported(malade(), vectors), replace=False).imported
    assert imported is not None

    asyncio.run(bench.service.check_vectors(imported.id))

    saved = bench.service.books.get(imported.id)
    assert saved is not None and saved.index_error_code == str(IndexFailure.VECTORS_DIFFER)


def test_passages_without_vectors_are_kept_to_be_indexed(tmp_path: Path) -> None:
    bench = Bench(tmp_path)

    imported = bench.service.import_book(exported(malade(), PassageSet(PASSAGES)), replace=False).imported

    assert imported is not None and bench.queue.checks == []
    view = bench.service.describe_passages(imported)
    assert view is not None and (view.state, view.passages) == (PassagesState.NOT_INDEXED, 3)


def test_passages_that_cannot_be_kept_leave_the_book_imported_without_them(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.passages.problem = PassageIndexProblem.FILE_UNUSABLE

    result = bench.service.import_book(exported(malade(), PassageSet(PASSAGES)), replace=False)

    assert result.imported is not None and result.passages_dropped


def test_a_file_without_passages_removes_those_left_under_its_address(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    first = bench.service.import_book(exported(malade(), PassageSet(PASSAGES)), replace=False).imported
    assert first is not None

    bench.service.import_book(exported(malade()), replace=True)

    assert bench.passages.get_state(library(first.id)) is None


# ---- Export ----


def test_a_book_of_the_library_is_exported_with_its_passages_and_vectors(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    book = bench.stored(malade())
    bench.passages.save_passages(library(book.id), PASSAGES)
    bench.passages.save_vectors(library(book.id), "bge-m3", [[1.0, 2.0]] * 3)

    file = bench.service.export(book.id)

    assert file is not None and file.file_name == "le-malade-imaginaire.json" and file.omitted == ExportOmission.NONE
    parsed = JsonBookArchive().parse(file.content)
    assert parsed.book == book
    assert parsed.passages is not None and parsed.passages.embedding_model == "bge-m3" and len(parsed.passages.vectors) == 3
    description = bench.service.describe_export(book.id)
    assert description.has_passages and description.omitted == ExportOmission.NONE


def test_a_book_without_passages_or_with_an_unusable_index_is_exported_alone(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    book = bench.stored(malade())
    bench.passages.save_passages(library(book.id), PASSAGES)
    bench.passages.problem = PassageIndexProblem.EXTENSION_MISSING

    file = bench.service.export(book.id)

    assert file is not None and b"passageIndex" not in file.content
    assert not bench.service.describe_export(book.id).has_passages


def test_an_example_is_exported_as_it_is_shipped(tmp_path: Path) -> None:
    file = Bench(tmp_path).service.export(CYRANO)

    assert file is not None and file.file_name == "cyrano-de-bergerac.json"
    parsed = JsonBookArchive().parse(file.content)
    assert parsed.passages is not None and parsed.passages.embedding_model == "bge-m3"


def test_a_book_not_analyzed_or_not_there_has_no_export(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    running = malade()
    running.status = BookStatus.RUNNING
    bench.stored(running)

    assert bench.service.export(running.id) is None
    assert bench.service.export(BookId.parse("nothing-here")) is None
    assert not bench.service.describe_export(running.id).has_passages


def test_the_name_of_the_file_is_plain_ascii_whatever_the_title(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    book = malade()
    book.title = 'Œuvres "complètes" de\nMolière / tome ' + "x" * 80
    bench.stored(book)
    nameless = malade("untitled")
    nameless.title = "«»"
    bench.stored(nameless)

    named = bench.service.export(book.id)
    unnamed = bench.service.export(nameless.id)

    assert named is not None and named.file_name == "uvres-completes-de-moliere-tome-" + "x" * 28 + ".json"
    assert unnamed is not None and unnamed.file_name == "book.json"


# ---- The examples ----


def test_an_example_is_copied_into_the_library_with_its_passages_to_be_checked(tmp_path: Path) -> None:
    bench = Bench(tmp_path)

    result = bench.service.add_example(CYRANO)

    assert result.added is not None and not result.passages_dropped
    copy = result.added
    assert str(copy.id) == "cyrano-de-bergerac-2" and copy.status == BookStatus.DONE and copy.sent_at == NOW
    state = bench.passages.get_state(library(copy.id))
    assert state is not None and state.embedding_model == "bge-m3" and state.unchecked
    assert bench.queue.checks == [copy.id]


def test_an_example_whose_title_is_in_the_library_or_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    assert bench.service.add_example(CYRANO).added is not None

    assert bench.service.add_example(CYRANO).rejection == ExampleRejection.DUPLICATE
    assert bench.service.add_example(BookId.parse("no-such-example")).rejection == ExampleRejection.NOT_FOUND


def test_an_example_is_indexed_on_demand_with_the_vectors_it_is_shipped_with(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    example = bench.service.examples.get(CYRANO)
    assert example is not None
    view = bench.service.describe_example_passages(example)
    assert view is not None and view.state == PassagesState.NOT_INDEXED and view.passages > 0

    assert bench.service.reindex(CYRANO)
    assert bench.queue.is_queued(CYRANO, BookShelf.EXAMPLES) and not bench.service.reindex(CYRANO)
    queued = bench.service.describe_example_passages(example)
    assert queued is not None and queued.state == PassagesState.INDEXING

    bench.queue.examples.clear()
    asyncio.run(bench.service.index_example(CYRANO))

    # The fake model makes other vectors than bge-m3: the example is indexed with new ones.
    key = BookKey(BookShelf.EXAMPLES, str(CYRANO))
    state = bench.passages.get_state(key)
    assert state is not None and state.passages == view.passages and not state.unchecked
    indexed = bench.service.describe_example_passages(example)
    assert indexed is not None and indexed.state == PassagesState.INDEXED
    assert bench.service.examples.get(CYRANO) == example


def test_a_copy_of_an_example_indexed_here_takes_its_checked_vectors(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    asyncio.run(bench.service.index_example(CYRANO))

    copy = bench.service.add_example(CYRANO).added

    assert copy is not None and bench.queue.checks == []
    state = bench.passages.get_state(library(copy.id))
    assert state is not None and not state.unchecked


def test_without_a_model_for_vectorization_an_example_says_nothing_of_its_passages(tmp_path: Path) -> None:
    bench = Bench(tmp_path, with_index=False)
    example = bench.service.examples.get(CYRANO)
    assert example is not None

    assert bench.service.describe_example_passages(example) is None
    assert not bench.service.reindex(CYRANO)
    copy = bench.service.add_example(CYRANO)
    assert copy.added is not None and copy.passages_dropped


def _floats(values: list[float]) -> array:  # type: ignore[type-arg]
    return array("f", values)


def test_the_file_of_an_export_holds_nothing_but_the_book(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    book = bench.stored(malade())

    file = bench.service.export(book.id)

    assert file is not None
    assert set(json.loads(file.content)) <= {
        "schemaVersion", "id", "title", "fileName", "summary", "storySummary", "plotSummary", "status", "partsDone",
        "partsTotal", "profilesDone", "profilesTotal", "providerName", "model", "partsSkipped", "inputTokens",
        "cachedInputTokens", "outputTokens", "sentAt", "startedAt", "updatedAt", "finishedAt", "characters",
    }  # fmt: skip


class CountingArchive(JsonBookArchive):
    def __init__(self) -> None:
        super().__init__()
        self.built = 0

    def export_with_passages(self, book: Book, passages: PassageSet) -> ArchivedBook:
        self.built += 1
        return super().export_with_passages(book, passages)


def test_what_a_big_export_leaves_out_is_found_once_until_its_passages_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every book counts as big: its file must be built to know what it leaves out.
    monkeypatch.setattr(book_service, "_EXPORT_TO_CHECK_BYTES", 0)
    bench = Bench(tmp_path)
    archive = CountingArchive()
    bench.service.archive = archive
    book = bench.stored(malade())
    bench.passages.save_passages(library(book.id), PASSAGES)
    bench.passages.save_vectors(library(book.id), "bge-m3", [[1.0, 2.0]] * 3)

    first = bench.service.describe_export(book.id)
    second = bench.service.describe_export(book.id)
    built_twice = archive.built
    bench.passages.save_vectors(library(book.id), "other-model", [[1.0, 2.0, 3.0]] * 3)
    bench.service.describe_export(book.id)

    assert first == second and first.has_passages
    assert built_twice == 1
    assert archive.built == 2

"""Turning the passages of a book into vectors, checking those that came with a file, and what the page of the book says of them
(BookIndexerTests in .NET)."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from livingpaper.application.book_indexer import BookIndexer, similarity
from livingpaper.application.chat_models import ChatFailureKind, ChatProviderError
from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    IndexFailure,
    PassageIndexProblem,
    PassagesState,
    PassagesView,
    StoredPassage,
    text_to_vectorize,
)
from livingpaper.application.settings import SettingsFileError
from livingpaper.domain.book import Book, BookId, BookStatus
from livingpaper.domain.providers import LlmProvider
from tests.analysis_fakes import EMBEDDING, ChosenModel, FakeEmbeddings, MemoryPassageIndex, vector_of

KEY = BookKey(BookShelf.LIBRARY, "the-lighthouse")
PASSAGES = [StoredPassage(number, f"Passage {number}.", ()) for number in range(1, 6)]


class Bench:
    def __init__(self) -> None:
        self.index = MemoryPassageIndex()
        self.settings = ChosenModel(embedding=EMBEDDING)
        self.embeddings = FakeEmbeddings()
        self.book = Book(BookId.new(), "The Lighthouse", "lighthouse.epub", datetime(2026, 12, 1, tzinfo=UTC))
        self.book.status = BookStatus.DONE
        self.seen: list[tuple[int, int]] = []

    def indexer(self) -> BookIndexer:
        return BookIndexer(self.index, self.settings, self.embeddings, passages_per_call=2)

    def update(self, change: Callable[[Book], None]) -> None:
        change(self.book)
        self.seen.append((self.book.index_done, self.book.index_total))

    def index_passages(self) -> IndexFailure | None:
        return asyncio.run(self.indexer().index_passages(KEY, self.update))

    def check(self) -> IndexFailure | None:
        return asyncio.run(self.indexer().check(KEY, self.update))

    def describe(self, queued: bool = False) -> PassagesView | None:
        return self.indexer().describe(self.book, KEY, queued)

    def with_vectors_of_a_file(self, model: str = "bge-m3", turned: bool = False) -> None:
        self.index.save_passages(KEY, PASSAGES)
        vectors = [vector_of(text_to_vectorize(passage)) for passage in PASSAGES]
        self.index.save_vectors(KEY, model, [[-v for v in vector] for vector in vectors] if turned else vectors, checked=False)


def test_passages_are_turned_into_vectors_a_few_at_a_time_with_their_scenes() -> None:
    bench = Bench()
    bench.index.save_passages(KEY, PASSAGES)

    assert bench.index_passages() is None

    assert [len(call) for call in bench.embeddings.calls] == [2, 2, 1]
    assert bench.embeddings.calls[0][0] == text_to_vectorize(PASSAGES[0])
    assert bench.index.get_state(KEY) is not None and bench.index.get_state(KEY).embedding_model == "bge-m3"  # type: ignore[union-attr]
    assert bench.seen == [(0, 5), (2, 5), (4, 5), (5, 5), (0, 0)]
    assert (bench.book.index_error_code, bench.book.embedding_tokens) == (None, 30)
    assert bench.describe() == PassagesView(PassagesState.INDEXED, 5, "bge-m3", None)


def test_a_book_with_no_passages_has_nothing_to_index() -> None:
    bench = Bench()

    assert bench.index_passages() is None
    assert bench.embeddings.calls == [] and bench.describe() == PassagesView(PassagesState.MISSING, 0, None, None)


@pytest.mark.parametrize(
    ("error", "failure"),
    [
        (ChatProviderError(ChatFailureKind.UNREACHABLE, "down"), IndexFailure.MODEL_UNREACHABLE),
        (ChatProviderError(ChatFailureKind.TIMED_OUT, "slow"), IndexFailure.MODEL_UNREACHABLE),
        (ChatProviderError(ChatFailureKind.HTTP, "no", 401), IndexFailure.KEY_REFUSED),
        (ChatProviderError(ChatFailureKind.HTTP, "no", 404), IndexFailure.CANNOT_VECTORIZE),
        (ChatProviderError(ChatFailureKind.HTTP, "no", 503), IndexFailure.PROVIDER_ERROR),
        (ChatProviderError(ChatFailureKind.INVALID_RESPONSE, "?"), IndexFailure.INVALID_REPLY),
        (RuntimeError("bug"), IndexFailure.UNEXPECTED),
    ],
)
def test_a_failure_is_written_on_the_book_and_keeps_nothing_half_done(error: Exception, failure: IndexFailure) -> None:
    bench = Bench()
    bench.index.save_passages(KEY, PASSAGES)
    bench.embeddings.failure, bench.embeddings.fail_from = error, 2

    assert bench.index_passages() == failure

    assert bench.book.index_error_code == str(failure) and (bench.book.index_done, bench.book.index_total) == (0, 0)
    assert bench.book.embedding_tokens == 10  # The first call was paid.
    assert bench.describe() == PassagesView(PassagesState.NOT_INDEXED, 5, None, failure)


def test_no_model_chosen_is_a_failure_of_its_own() -> None:
    bench = Bench()
    bench.index.save_passages(KEY, PASSAGES)
    bench.settings.embedding = None

    assert bench.index_passages() == IndexFailure.NO_MODEL
    assert bench.describe() is None  # The feature is off: the page says nothing.


def test_vectors_of_a_file_made_by_the_chosen_model_are_checked_with_one_passage() -> None:
    bench = Bench()
    bench.with_vectors_of_a_file(model="BGE-M3:latest")

    assert bench.describe() == PassagesView(PassagesState.UNCHECKED, 5, "BGE-M3:latest", None)
    assert bench.check() is None

    assert [len(call) for call in bench.embeddings.calls] == [1]
    assert bench.describe() == PassagesView(PassagesState.INDEXED, 5, "BGE-M3:latest", None)


def test_vectors_of_a_file_that_differ_are_kept_unchecked_and_say_so() -> None:
    bench = Bench()
    bench.with_vectors_of_a_file(turned=True)

    assert bench.check() == IndexFailure.VECTORS_DIFFER

    assert bench.describe() == PassagesView(PassagesState.UNCHECKED, 5, "bge-m3", IndexFailure.VECTORS_DIFFER)
    # Asked again, they are computed anew.
    assert bench.index_passages() is None
    assert [len(call) for call in bench.embeddings.calls] == [1, 1, 2, 2, 1]
    assert bench.describe() == PassagesView(PassagesState.INDEXED, 5, "bge-m3", None)


def test_indexing_vectors_of_a_file_that_match_only_checks_them() -> None:
    bench = Bench()
    bench.with_vectors_of_a_file()

    assert bench.index_passages() is None
    assert [len(call) for call in bench.embeddings.calls] == [1]


def test_nothing_is_checked_for_another_model_and_its_vectors_are_outdated() -> None:
    bench = Bench()
    bench.with_vectors_of_a_file(model="nomic-embed-text")
    bench.book.index_error_code = str(IndexFailure.VECTORS_DIFFER)

    assert bench.check() is None and bench.embeddings.calls == []
    assert bench.describe() == PassagesView(PassagesState.OUTDATED, 5, "nomic-embed-text", None)


def test_a_queued_book_shows_its_progress_or_its_check() -> None:
    bench = Bench()
    bench.with_vectors_of_a_file()

    assert bench.describe(queued=True) == PassagesView(PassagesState.CHECKING, 5, "bge-m3", None)
    bench.book.index_done, bench.book.index_total = 2, 5
    assert bench.describe(queued=True) == PassagesView(PassagesState.INDEXING, 5, "bge-m3", None, 2, 5)


def test_an_index_that_cannot_be_used_turns_the_feature_off() -> None:
    bench = Bench()
    bench.index.save_passages(KEY, PASSAGES)
    bench.index.problem = PassageIndexProblem.FILE_UNUSABLE

    assert not bench.indexer().is_on() and bench.describe() is None
    assert bench.index_passages() == IndexFailure.INDEX_UNUSABLE


def test_settings_that_cannot_be_read_turn_the_feature_off() -> None:
    class Unreadable:
        def embedding_provider(self) -> LlmProvider | None:
            raise SettingsFileError("settings.json", "broken")

    bench = Bench()
    indexer = BookIndexer(bench.index, Unreadable(), bench.embeddings)

    assert not indexer.is_on() and indexer.describe(bench.book, KEY, queued=False) is None
    assert asyncio.run(indexer.index_passages(KEY, bench.update)) == IndexFailure.NO_MODEL


def test_similarity_is_the_cosine_and_zero_without_a_direction() -> None:
    assert similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert similarity([1.0, 0.0], [0.0, 2.0]) == pytest.approx(0.0)
    assert similarity([0.0, 0.0], [1.0, 1.0]) == 0.0

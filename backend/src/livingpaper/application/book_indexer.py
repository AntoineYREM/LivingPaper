"""Turns the passages kept for a book into vectors, with the model chosen for vectorization, and says where a book is with them
(BookIndexer in .NET). Used at the end of an analysis and when the user asks to index a book again. Vectors that came with a file
are only used once the model chosen here is seen to make the same ones; else new ones are computed when the user asks. New vectors
replace the earlier ones only when all of them are made. A failure never stops what called it: it is written on the book.

The index blocks (SQLite): its calls run in a thread."""

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable, Sequence
from typing import Protocol

from livingpaper.application.chat_models import (
    ChatFailureKind,
    ChatProviderError,
    EmbeddingModel,
    EmbeddingModelFactory,
    UsageMeter,
)
from livingpaper.application.passages import (
    BookKey,
    IndexFailure,
    PassageIndex,
    PassageIndexState,
    PassageIndexUnusableError,
    PassagesState,
    PassagesView,
    same_embedding_model,
    text_to_vectorize,
)
from livingpaper.application.settings import SettingsFileError
from livingpaper.domain.book import Book
from livingpaper.domain.providers import LlmProvider

logger = logging.getLogger(__name__)

# Passages sent in one call to the model.
PASSAGES_PER_CALL = 16
# Vectors of a file are those of the model when the vector it makes of the same passage points the same way, at least this much
# (cosine similarity): the same model on another machine differs by rounding only.
SAME_VECTOR_SIMILARITY = 0.99

# Changes the book and saves it, one change at a time (the caller knows how).
Update = Callable[[Callable[[Book], None]], None]


class EmbeddingModelSource(Protocol):
    def embedding_provider(self) -> LlmProvider | None:
        """The model chosen for vectorization, with its key; None when none is chosen. Raises SettingsFileError."""
        ...


class BookIndexer:
    def __init__(
        self,
        index: PassageIndex,
        settings: EmbeddingModelSource,
        embeddings: EmbeddingModelFactory,
        passages_per_call: int = PASSAGES_PER_CALL,
    ) -> None:
        self.index = index
        self.settings = settings
        self.embeddings = embeddings
        self.passages_per_call = max(1, passages_per_call)

    def is_on(self) -> bool:
        """The passages are made and kept: a model for vectorization is chosen, and the index can be used here."""
        try:
            return self.index.check() is None and self.settings.embedding_provider() is not None
        except SettingsFileError:
            return False

    async def index_passages(self, key: BookKey, update: Update) -> IndexFailure | None:
        """None when the passages are indexed (or there is none), else why not."""
        return await self._run(update, lambda usage: self._vectorize(key, update, usage))

    async def check(self, key: BookKey, update: Update) -> IndexFailure | None:
        """Checks the vectors that came with the file of a book, with one passage: nothing else is computed. Nothing happens when
        there is nothing to check with the model chosen."""
        try:
            provider = self.settings.embedding_provider()
            state = None if provider is None else await asyncio.to_thread(self.index.get_state, key)
        except (PassageIndexUnusableError, SettingsFileError):
            return None  # The page of the book says that the feature is off.
        if provider is None or state is None or not _can_be_checked(state, provider):
            return None

        async def work(usage: UsageMeter) -> IndexFailure | None:
            model = self._create(provider)
            if model is None:
                return IndexFailure.MODEL_UNREACHABLE
            if not await self._same_vectors(model, key, usage):
                return IndexFailure.VECTORS_DIFFER
            await asyncio.to_thread(self.index.mark_checked, key)
            return None

        return await self._run(update, work)

    def describe(self, book: Book, key: BookKey, queued: bool) -> PassagesView | None:
        """What the page of a book says about its passages. None when the feature is off (no model for vectorization, or an index
        that cannot be used): the page then says nothing. queued: an indexing of the book is waiting or running."""
        try:
            if self.index.check() is not None:
                return None
            provider = self.settings.embedding_provider()
            if provider is None:
                return None
            state = self.index.get_state(key)
        except (PassageIndexUnusableError, SettingsFileError):
            return None
        if state is None:
            return PassagesView(PassagesState.MISSING, 0, None, _failure(book))
        return _view(book, state, provider, queued)

    def describe_example(self, progress: Book, key: BookKey, passages: int, queued: bool) -> PassagesView | None:
        """The same for an example, which is never changed itself: progress holds what is known of its indexing here. passages: the
        number it is shipped with, shown until they are put in the index."""
        try:
            if self.index.check() is not None:
                return None
            provider = self.settings.embedding_provider()
            if provider is None:
                return None
            state = self.index.get_state(key)
        except (PassageIndexUnusableError, SettingsFileError):
            return None
        if state is not None:
            return _view(progress, state, provider, queued)
        if queued:
            return PassagesView(PassagesState.INDEXING, passages, None, None, 0, passages)
        return PassagesView(PassagesState.NOT_INDEXED, passages, None, _failure(progress))

    # ---- The work ----

    async def _run(self, update: Update, work: Callable[[UsageMeter], Awaitable[IndexFailure | None]]) -> IndexFailure | None:
        usage = UsageMeter()
        failure: IndexFailure | None
        try:
            failure = await work(usage)
        except ChatProviderError as error:
            failure = _classify(error)
        except PassageIndexUnusableError:
            failure = IndexFailure.INDEX_UNUSABLE
        except Exception as error:
            # The kind of error only: its message could hold a passage.
            logger.warning("The passages could not be indexed: %s.", type(error).__name__)
            failure = IndexFailure.UNEXPECTED

        def done(book: Book) -> None:
            book.index_done = book.index_total = 0
            book.index_error_code = None if failure is None else str(failure)
            # The tokens were spent even when the work failed.
            book.embedding_tokens += usage.input_tokens

        update(done)
        return failure

    async def _vectorize(self, key: BookKey, update: Update, usage: UsageMeter) -> IndexFailure | None:
        try:
            provider = self.settings.embedding_provider()
        except SettingsFileError:
            provider = None
        if provider is None:
            return IndexFailure.NO_MODEL
        passages = await asyncio.to_thread(self.index.get_passages, key)
        if not passages:
            return None
        model = self._create(provider)
        if model is None:
            return IndexFailure.MODEL_UNREACHABLE
        state = await asyncio.to_thread(self.index.get_state, key)
        if state is not None and _can_be_checked(state, provider) and await self._same_vectors(model, key, usage):
            await asyncio.to_thread(self.index.mark_checked, key)
            return None

        total = len(passages)

        def start(book: Book) -> None:
            book.index_done, book.index_total = 0, total
            book.index_error_code = None

        update(start)
        vectors: list[list[float]] = []
        for first in range(0, total, self.passages_per_call):
            group = passages[first : first + self.passages_per_call]
            vectors.extend(await model.embed([text_to_vectorize(passage) for passage in group], usage))
            done = len(vectors)

            def advance(book: Book, done: int = done) -> None:
                book.index_done = done

            update(advance)
        try:
            await asyncio.to_thread(self.index.save_vectors, key, provider.model, vectors)
        except ValueError:
            return IndexFailure.INVALID_REPLY  # Vectors of different sizes from one call to another.
        return None

    def _create(self, provider: LlmProvider) -> EmbeddingModel | None:
        """None when the address of the model cannot be used."""
        try:
            return self.embeddings.create(provider)
        except ValueError:
            return None

    async def _same_vectors(self, model: EmbeddingModel, key: BookKey, usage: UsageMeter) -> bool:
        passages = await asyncio.to_thread(self.index.get_passages, key)
        kept = await asyncio.to_thread(self.index.get_vectors, key)
        if not passages or not kept:
            return False
        made = await model.embed([text_to_vectorize(passages[0])], usage)
        return len(made[0]) == len(kept[0]) and similarity(made[0], kept[0]) >= SAME_VECTOR_SIMILARITY


def similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """The cosine of the angle between two vectors of the same size; 0 when one has no direction."""
    product = sum(a * b for a, b in zip(left, right, strict=True))
    left_squares = sum(a * a for a in left)
    right_squares = sum(b * b for b in right)
    return product / math.sqrt(left_squares * right_squares) if left_squares > 0 and right_squares > 0 else 0.0


def _view(book: Book, state: PassageIndexState, provider: LlmProvider, queued: bool) -> PassagesView:
    if queued:
        # Vectors of a file with nothing counted yet: they are being checked.
        if state.unchecked and book.index_total == 0:
            return PassagesView(PassagesState.CHECKING, state.passages, state.embedding_model, None)
        return PassagesView(
            PassagesState.INDEXING, state.passages, state.embedding_model, None, book.index_done, book.index_total
        )
    failure = _failure(book)
    if state.embedding_model is None:
        return PassagesView(PassagesState.NOT_INDEXED, state.passages, None, failure)
    if not same_embedding_model(state.embedding_model, provider.model):
        # What a check found about another model says nothing any more.
        kept = None if failure == IndexFailure.VECTORS_DIFFER else failure
        return PassagesView(PassagesState.OUTDATED, state.passages, state.embedding_model, kept)
    if state.unchecked:
        return PassagesView(PassagesState.UNCHECKED, state.passages, state.embedding_model, failure)
    return PassagesView(PassagesState.INDEXED, state.passages, state.embedding_model, None)


def _failure(book: Book) -> IndexFailure | None:
    try:
        return None if book.index_error_code is None else IndexFailure(book.index_error_code)
    except ValueError:
        return None


def _can_be_checked(state: PassageIndexState, provider: LlmProvider) -> bool:
    return state.unchecked and state.embedding_model is not None and same_embedding_model(state.embedding_model, provider.model)


def _classify(error: ChatProviderError) -> IndexFailure:
    if error.kind in (ChatFailureKind.UNREACHABLE, ChatFailureKind.TIMED_OUT):
        return IndexFailure.MODEL_UNREACHABLE
    if error.kind == ChatFailureKind.HTTP:
        if error.status_code in (401, 403):
            return IndexFailure.KEY_REFUSED
        if error.status_code in (400, 404, 405, 422, 501):
            return IndexFailure.CANNOT_VECTORIZE
        return IndexFailure.PROVIDER_ERROR
    return IndexFailure.INVALID_REPLY

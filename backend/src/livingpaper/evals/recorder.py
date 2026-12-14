"""What each try was made from and what it cost (RetrievalRecorder, PassageCheck and PassageQuotes in .NET). The recorder stands
between the chat of the application and its models and index: it passes every call on, and keeps what the try in progress searched,
found and cost. Tries are made one at a time (begin, then the reply, then trace). Every token is also added to the total of the run."""

from array import array
from collections.abc import AsyncIterator, Sequence

from livingpaper.application.chat_models import (
    ChatMessage,
    ConversationModel,
    ConversationModelFactory,
    EmbeddingModel,
    EmbeddingModelFactory,
    SearchTool,
    ToolReply,
    UsageMeter,
)
from livingpaper.application.passage_retriever import combine
from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    FoundPassage,
    PassageIndex,
    PassageIndexProblem,
    PassageIndexState,
    PassageIndexUnusableError,
    StoredPassage,
    same_embedding_model,
)
from livingpaper.domain.book import Book
from livingpaper.domain.providers import LlmProvider
from livingpaper.evals.files import EvalError
from livingpaper.evals.questions import EvalQuestion, QuestionSet
from livingpaper.evals.records import TokenUsage, TryTrace


def appears(quote: str, text: str) -> bool:
    """A phrase of the book, as a question gives it, against the text of a passage: the case, the line breaks and the number of
    spaces do not count, since a book file breaks its lines where it likes. The typographic apostrophe counts as the plain one."""
    return _flatten(quote).casefold() in _flatten(text).casefold()


def _flatten(text: str) -> str:
    # split() also splits at no-break spaces, frequent before French punctuation.
    return " ".join(text.replace("’", "'").split())


def check_passages(index: PassageIndex, book: Book, embedding_model: str, questions: QuestionSet) -> None:
    """Before a run that searches the passages: the chat would fall back to the whole story without a word when the book is not
    indexed with the model, and the run would measure something else than asked. A phrase that is in no passage (a typing mistake)
    would be counted as never found."""
    problem = index.check()
    if problem is not None:
        raise EvalError(f"The passages cannot be searched here ({problem}).")
    key = BookKey(BookShelf.LIBRARY, str(book.id))
    try:
        state = index.get_state(key)
        if state is None:
            raise EvalError(
                f"The book {book.id} has no passages in this folder: analyze it with a model for vectorization chosen."
            )
        if state.embedding_model is None or not same_embedding_model(state.embedding_model, embedding_model):
            raise EvalError(
                f"The passages of {book.id} are not indexed with {embedding_model} (they are with {state.embedding_model or 'no model'})."
            )
        passages = index.get_passages(key)
    except PassageIndexUnusableError as error:
        raise EvalError(str(error)) from None
    absent = [
        item.id
        for item in questions.items
        if item.passage_quotes is not None
        and any(not any(appears(quote, passage.text) for passage in passages) for quote in item.passage_quotes)
    ]
    if absent:
        raise EvalError(f"A phrase of these questions is in no passage of the book: {', '.join(absent)}.")


def _pascal(code: str) -> str:
    return code[:1].upper() + code[1:]


class RetrievalRecorder:
    """Without a model for vectorization and an index (the whole story), it only counts the tokens."""

    def __init__(
        self,
        models: ConversationModelFactory,
        embeddings: EmbeddingModelFactory | None = None,
        index: PassageIndex | None = None,
        total: UsageMeter | None = None,
    ) -> None:
        self.models = models
        self.embeddings = embeddings
        self.index = index
        self.total = total
        self._reply = UsageMeter()
        self._query: UsageMeter | None = None
        self._text: str | None = None
        self._found: list[FoundPassage] | None = None

    def begin(self) -> None:
        self._reply, self._query, self._text, self._found = UsageMeter(), None, None, None

    def trace(self, question: EvalQuestion, notices: Sequence[str], seconds: float) -> TryTrace:
        expected_found: bool | None = None
        if self.index is not None and question.passage_quotes is not None:
            quotes = question.passage_quotes
            expected_found = any(appears(quote, found.passage.text) for found in self._found or [] for quote in quotes)
        return TryTrace(
            self._text,
            [found.passage.number for found in self._found] if self._found is not None else None,
            [round(found.distance, 4) for found in self._found] if self._found is not None else None,
            expected_found,
            [_pascal(notice) for notice in notices] or None,
            TokenUsage.of(self._reply),
            TokenUsage.of(self._query) if self._query is not None else None,
            round(seconds, 1),
        )

    def count(self, call: UsageMeter, into: UsageMeter) -> None:
        into.add(call.input_tokens, call.cached_input_tokens, call.output_tokens)
        if self.total is not None:
            self.total.add(call.input_tokens, call.cached_input_tokens, call.output_tokens)

    def query_meter(self) -> UsageMeter:
        if self._query is None:
            self._query = UsageMeter()
        return self._query

    def reply_meter(self) -> UsageMeter:
        return self._reply

    def found(self, found: list[FoundPassage], count: int) -> None:
        # A second search in the same try is that of the last message: kept as the chat puts the two together.
        kept = found if self._found is None else combine(self._found, found, count)
        self._found = kept or None

    def heard(self, texts: list[str]) -> None:
        self._text = "\n---\n".join(texts) if texts else None

    # ---- The models (ConversationModelFactory, EmbeddingModelFactory) ----

    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> ConversationModel:
        return _RecordedChat(self, self.models.create(provider, retry_passing_failures))

    def embedding_models(self) -> "EmbeddingModelFactory":
        return _RecordedEmbeddings(self)

    def passage_index(self) -> PassageIndex:
        return _RecordedIndex(self)


class _RecordedChat:
    """The reply is streamed; complete writes the search query; answer_or_search (the tool mode) is a reply when it answers, and the
    writing of a query when it asks to search."""

    def __init__(self, owner: RetrievalRecorder, model: ConversationModel) -> None:
        self.owner = owner
        self.model = model

    async def stream(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> AsyncIterator[str]:
        call = UsageMeter()
        try:
            async for piece in self.model.stream(messages, call):
                yield piece
        finally:
            # A reply that fails half way has cost tokens too.
            self.owner.count(call, self.owner.reply_meter())
            _also(call, usage)

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        call = UsageMeter()
        try:
            return await self.model.complete(messages, call)
        finally:
            self.owner.count(call, self.owner.query_meter())
            _also(call, usage)

    async def answer_or_search(self, messages: list[ChatMessage], tool: SearchTool, usage: UsageMeter | None = None) -> ToolReply:
        call = UsageMeter()
        answered = False
        try:
            reply = await self.model.answer_or_search(messages, tool, call)
            answered = reply.text is not None
            return reply
        finally:
            self.owner.count(call, self.owner.reply_meter() if answered else self.owner.query_meter())
            _also(call, usage)


def _also(call: UsageMeter, usage: UsageMeter | None) -> None:
    if usage is not None:
        usage.add(call.input_tokens, call.cached_input_tokens, call.output_tokens)


class _RecordedEmbeddings:
    def __init__(self, owner: RetrievalRecorder) -> None:
        self.owner = owner

    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> EmbeddingModel:
        if self.owner.embeddings is None:
            raise RuntimeError("No model for vectorization was given.")
        return _RecordedEmbedding(self.owner, self.owner.embeddings.create(provider, retry_passing_failures))


class _RecordedEmbedding:
    def __init__(self, owner: RetrievalRecorder, model: EmbeddingModel) -> None:
        self.owner = owner
        self.model = model

    async def embed(self, texts: list[str], usage: UsageMeter | None = None) -> list[list[float]]:
        self.owner.heard(texts)
        return await self.model.embed(texts, usage)


class _RecordedIndex:
    """Reads the index of the data folder; never changes it."""

    def __init__(self, owner: RetrievalRecorder) -> None:
        if owner.index is None:
            raise RuntimeError("No index was given.")
        self.owner = owner
        self.index: PassageIndex = owner.index

    def check(self) -> PassageIndexProblem | None:
        return self.index.check()

    def save_passages(self, book: BookKey, passages: Sequence[StoredPassage]) -> None:
        raise NotImplementedError("The evaluation tool does not change the index.")

    def save_vectors(self, book: BookKey, embedding_model: str, vectors: Sequence[Sequence[float]], checked: bool = True) -> None:
        raise NotImplementedError("The evaluation tool does not change the index.")

    def mark_checked(self, book: BookKey) -> None:
        raise NotImplementedError("The evaluation tool does not change the index.")

    def delete(self, book: BookKey) -> None:
        raise NotImplementedError("The evaluation tool does not change the index.")

    def get_vectors(self, book: BookKey) -> list[array]:  # type: ignore[type-arg]
        return self.index.get_vectors(book)

    def get_state(self, book: BookKey) -> PassageIndexState | None:
        return self.index.get_state(book)

    def get_passages(self, book: BookKey) -> list[StoredPassage]:
        return self.index.get_passages(book)

    def search(self, book: BookKey, query: Sequence[float], count: int) -> list[FoundPassage]:
        found = self.index.search(book, query, count)
        self.owner.found(found, count)
        return found

"""The ports through which the application talks to an AI: a chat model and an embedding model, reached through an OpenAI-compatible
API. Faked in tests, which never call a real provider."""

import threading
from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from livingpaper.domain.providers import LlmProvider


class ChatFailureKind(StrEnum):
    """Why a call to a model failed. The settings page uses it to tell the user what to fix, and the retry policy to know whether
    trying again can help."""

    # The provider could not be reached (DNS, connection refused or reset).
    UNREACHABLE = "Unreachable"
    # The provider did not answer, or stopped sending, within the time limit.
    TIMED_OUT = "TimedOut"
    # The provider answered with an HTTP error status (see status_code).
    HTTP = "Http"
    # The connection ended before the end of the reply: what arrived is only its start.
    STREAM_CUT = "StreamCut"
    # The provider answered, but not in the format of the API.
    INVALID_RESPONSE = "InvalidResponse"
    # The reply ended without any text.
    EMPTY_REPLY = "EmptyReply"
    # The reply went over a limit: reading stopped.
    REPLY_TOO_LONG = "ReplyTooLong"
    # The provider's content filter stopped the reply.
    CONTENT_FILTERED = "ContentFiltered"


class ChatProviderError(Exception):
    """A call to a model failed. The message is in English and never holds the body of an HTTP error (it could echo secrets), the
    address (it may carry credentials), the key, or any text of a book or a conversation."""

    def __init__(self, kind: ChatFailureKind, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code

    @property
    def is_transient(self) -> bool:
        """Trying again can help: the provider is busy (429), failing (5xx) or slow (408, time limit), or the network dropped. A
        refusal (400, 401, 403, 404...), an unreadable answer and a content filter would answer the same again."""
        if self.kind in (
            ChatFailureKind.UNREACHABLE,
            ChatFailureKind.TIMED_OUT,
            ChatFailureKind.STREAM_CUT,
            ChatFailureKind.EMPTY_REPLY,
        ):
            return True
        status = self.status_code
        return self.kind == ChatFailureKind.HTTP and status is not None and (status in (408, 429) or status >= 500)


@dataclass(frozen=True)
class ChatMessage:
    # "system", "user" or "assistant".
    role: str
    content: str


class UsageMeter:
    """Adds up the tokens of several calls to a model: one analysis makes many calls. The provider reports the counts when it can;
    calls that report nothing add nothing."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.input_tokens = 0
        self.cached_input_tokens = 0
        self.output_tokens = 0

    def add(self, input_tokens: int, cached_input_tokens: int, output_tokens: int) -> None:
        if min(input_tokens, cached_input_tokens, output_tokens) < 0:
            raise ValueError("A token count is never negative.")
        with self._lock:
            self.input_tokens += input_tokens
            self.cached_input_tokens += cached_input_tokens
            self.output_tokens += output_tokens


class ChatBill:
    """The tokens of one visitor message: the reply, the search query, the embeddings and the sorting of the passages."""

    def __init__(self) -> None:
        self.reply = UsageMeter()
        self.search = UsageMeter()
        self.embedding = UsageMeter()
        # The second sort of the passages (RAG_RERANK): its provider says what it cost.
        self.rerank = UsageMeter()
        self.rerank_cost = Decimal(0)
        self.rerank_model_id = ""
        self.chat_model_id = ""
        self.embedding_model_id = ""


class ChatModel(Protocol):
    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        """The whole reply; the tokens it used are added to usage. Raises ChatProviderError."""
        ...


@dataclass(frozen=True)
class SearchTool:
    """A tool the model may call before it answers: its name, and when to call it (a prompt). It takes one text, "query"."""

    name: str
    description: str


@dataclass(frozen=True)
class ToolReply:
    """What a model given a tool did: it answered (text), or it asked to search (query). One of the two."""

    text: str | None = None
    query: str | None = None


class ConversationModel(ChatModel, Protocol):
    """A model that also writes its reply piece by piece, and can be given a tool: the chat with a character."""

    def stream(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> AsyncIterator[str]:
        """The reply, piece by piece, as the model writes it. Raises ChatProviderError, at the start or in the middle: STREAM_CUT
        when the reply stopped before its end, EMPTY_REPLY when it holds no text, CONTENT_FILTERED, REPLY_TOO_LONG."""
        ...

    async def answer_or_search(self, messages: list[ChatMessage], tool: SearchTool, usage: UsageMeter | None = None) -> ToolReply:
        """The whole reply, or the query the model wants to search with. Raises ChatProviderError: a provider or a model that
        does not take tools refuses the call (HTTP 400, 404, 422...)."""
        ...


class EmbeddingModel(Protocol):
    async def embed(self, texts: list[str], usage: UsageMeter | None = None) -> list[list[float]]:
        """One vector for each text, in their order; all of the same size, finite and not all zeros. No text: no call. The tokens
        the provider reports are added to usage, as input tokens. Raises ChatProviderError."""
        ...


class ChatModelFactory(Protocol):
    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> ChatModel:
        """The settings can change at any time, so a client is asked for when needed instead of kept. retry_passing_failures: False
        where the answer must come at once (the connection test): a wrong address would make the user wait through the retries."""
        ...


class ConversationModelFactory(Protocol):
    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> ConversationModel: ...


class EmbeddingModelFactory(Protocol):
    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> EmbeddingModel: ...

"""Tries a call to a model again when it fails for a passing reason (see ChatProviderError.is_transient): after each wait of
"delays" (2, 5 then 10 seconds by default), so a call is made at most four times. A refusal (400, 401, 403, 404), an unreadable
answer or a content filter would answer the same again and are raised at once (RetryingChatModel and the retries of the embeddings
in .NET)."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence

from livingpaper.application.chat_models import (
    ChatMessage,
    ChatProviderError,
    ConversationModel,
    EmbeddingModel,
    SearchTool,
    ToolReply,
    UsageMeter,
)

DEFAULT_DELAYS = (2.0, 5.0, 10.0)

logger = logging.getLogger(__name__)

Wait = Callable[[float], Awaitable[None]]


def _log_retry(error: ChatProviderError, attempt: int, delays: tuple[float, ...]) -> None:
    # Only the kind of failure and the status: never an answer, a book or a message.
    logger.warning(
        "The language model call failed (%s, HTTP status %s); try %d of %d in %s s.",
        error.kind,
        error.status_code,
        attempt + 2,
        len(delays) + 1,
        delays[attempt],
    )


async def _retried[T](call: Callable[[], Awaitable[T]], delays: tuple[float, ...], wait: Wait) -> T:
    attempt = 0
    while True:
        try:
            return await call()
        except ChatProviderError as error:
            if not error.is_transient or attempt >= len(delays):
                raise
            _log_retry(error, attempt, delays)
            await wait(delays[attempt])
            attempt += 1


class RetryingChatModel:
    def __init__(self, inner: ConversationModel, delays: Sequence[float] = DEFAULT_DELAYS, wait: Wait = asyncio.sleep) -> None:
        self.inner = inner
        self.delays = tuple(delays)
        self.wait = wait

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        return await _retried(lambda: self.inner.complete(messages, usage), self.delays, self.wait)

    async def answer_or_search(self, messages: list[ChatMessage], tool: SearchTool, usage: UsageMeter | None = None) -> ToolReply:
        return await _retried(lambda: self.inner.answer_or_search(messages, tool, usage), self.delays, self.wait)

    async def stream(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> AsyncIterator[str]:
        """Tried again only while nothing was handed out: once a piece went to the reader, a second reply would be glued to the
        first one. After that, a failure ends the stream with its error."""
        attempt = 0
        while True:
            delivered = False
            try:
                async for piece in self.inner.stream(messages, usage):
                    delivered = True
                    yield piece
                return
            except ChatProviderError as error:
                if delivered or not error.is_transient or attempt >= len(self.delays):
                    raise
                _log_retry(error, attempt, self.delays)
            await self.wait(self.delays[attempt])
            attempt += 1


class RetryingEmbeddingModel:
    def __init__(self, inner: EmbeddingModel, delays: Sequence[float] = DEFAULT_DELAYS, wait: Wait = asyncio.sleep) -> None:
        self.inner = inner
        self.delays = tuple(delays)
        self.wait = wait

    async def embed(self, texts: list[str], usage: UsageMeter | None = None) -> list[list[float]]:
        return await _retried(lambda: self.inner.embed(texts, usage), self.delays, self.wait)

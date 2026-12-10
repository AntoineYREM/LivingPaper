"""Tries a call to a model again when it fails for a passing reason (see ChatProviderError.is_transient): after each wait of
"delays" (2, 5 then 10 seconds by default), so a call is made at most four times. A refusal (400, 401, 403, 404), an unreadable
answer or a content filter would answer the same again and are raised at once (RetryingChatModel and the retries of the embeddings
in .NET)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence

from livingpaper.application.chat_models import ChatMessage, ChatModel, ChatProviderError, EmbeddingModel, UsageMeter

DEFAULT_DELAYS = (2.0, 5.0, 10.0)

logger = logging.getLogger(__name__)

Wait = Callable[[float], Awaitable[None]]


async def _retried[T](call: Callable[[], Awaitable[T]], delays: tuple[float, ...], wait: Wait) -> T:
    attempt = 0
    while True:
        try:
            return await call()
        except ChatProviderError as error:
            if not error.is_transient or attempt >= len(delays):
                raise
            delay = delays[attempt]
            # Only the kind of failure and the status: never an answer, a book or a message.
            logger.warning(
                "The language model call failed (%s, HTTP status %s); try %d of %d in %s s.",
                error.kind,
                error.status_code,
                attempt + 2,
                len(delays) + 1,
                delay,
            )
            attempt += 1
            await wait(delay)


class RetryingChatModel:
    def __init__(self, inner: ChatModel, delays: Sequence[float] = DEFAULT_DELAYS, wait: Wait = asyncio.sleep) -> None:
        self.inner = inner
        self.delays = tuple(delays)
        self.wait = wait

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        return await _retried(lambda: self.inner.complete(messages, usage), self.delays, self.wait)


class RetryingEmbeddingModel:
    def __init__(self, inner: EmbeddingModel, delays: Sequence[float] = DEFAULT_DELAYS, wait: Wait = asyncio.sleep) -> None:
        self.inner = inner
        self.delays = tuple(delays)
        self.wait = wait

    async def embed(self, texts: list[str], usage: UsageMeter | None = None) -> list[list[float]]:
        return await _retried(lambda: self.inner.embed(texts, usage), self.delays, self.wait)

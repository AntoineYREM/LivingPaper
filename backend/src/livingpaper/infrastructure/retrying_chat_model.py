"""Tries a call to a language model again when it fails for a passing reason (see ChatProviderError.is_transient): after each wait
of "delays" (2, 5 then 10 seconds by default), so a call is made at most four times. A refusal (400, 401, 403, 404), an unreadable
answer or a content filter would answer the same again and are raised at once (RetryingChatModel in .NET)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence

from livingpaper.application.chat_models import ChatMessage, ChatModel, ChatProviderError, UsageMeter

DEFAULT_DELAYS = (2.0, 5.0, 10.0)

logger = logging.getLogger(__name__)


class RetryingChatModel:
    def __init__(
        self,
        inner: ChatModel,
        delays: Sequence[float] = DEFAULT_DELAYS,
        wait: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.inner = inner
        self.delays = tuple(delays)
        self.wait = wait

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        attempt = 0
        while True:
            try:
                return await self.inner.complete(messages, usage)
            except ChatProviderError as error:
                if not error.is_transient or attempt >= len(self.delays):
                    raise
                delay = self.delays[attempt]
                # Only the kind of failure and the status: never an answer, a book or a message.
                logger.warning(
                    "The language model call failed (%s, HTTP status %s); try %d of %d in %s s.",
                    error.kind,
                    error.status_code,
                    attempt + 2,
                    len(self.delays) + 1,
                    delay,
                )
                attempt += 1
                await self.wait(delay)

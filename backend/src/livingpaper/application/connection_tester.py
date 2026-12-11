"""Sends one short message (the prompt llm.connectionTest of the prompts file, "Reply with the single word: pong" by default) and
reads what comes back: a reply for a chat model, a vector for an embedding model. One try only and a time limit: a wrong address must
show its error at once, not after the retries of a real call. Any usable answer means the connection works; what it says does not
matter."""

import asyncio
from collections.abc import Awaitable, Callable

from livingpaper.application.chat_models import (
    ChatFailureKind,
    ChatMessage,
    ChatModelFactory,
    ChatProviderError,
    EmbeddingModelFactory,
)
from livingpaper.application.connections import ConnectionFailure, ConnectionTestResult
from livingpaper.application.prompts import PromptFileError, PromptKeys, PromptProvider
from livingpaper.application.tracing import NoTracing, Tracing, traced
from livingpaper.domain.providers import LlmProvider

# A model that thinks before answering can take a while; a dead address is reported long before this.
DEFAULT_TIMEOUT = 60.0


class LlmConnectionTester:
    def __init__(
        self,
        chats: ChatModelFactory,
        embeddings: EmbeddingModelFactory,
        prompts: PromptProvider,
        timeout: float = DEFAULT_TIMEOUT,
        tracing: Tracing | None = None,
    ) -> None:
        self.chats = chats
        self.tracing = tracing or NoTracing()
        self.embeddings = embeddings
        self.prompts = prompts
        self.timeout = timeout

    async def test_chat(self, provider: LlmProvider) -> ConnectionTestResult:
        async def call(message: str) -> None:
            model = self.chats.create(provider, retry_passing_failures=False)
            # A trace of its own: the test is part of no analysis and no chat.
            await traced(self.tracing.config("connection-test"), lambda: model.complete([ChatMessage("user", message)]))

        return await self._run(call)

    async def test_embedding(self, provider: LlmProvider) -> ConnectionTestResult:
        async def call(message: str) -> None:
            await self.embeddings.create(provider, retry_passing_failures=False).embed([message])

        return await self._run(call)

    async def _run(self, call: Callable[[str], Awaitable[None]]) -> ConnectionTestResult:
        try:
            message = self.prompts.render(PromptKeys.CONNECTION_TEST, {})
        except PromptFileError as error:
            return ConnectionTestResult.failed(ConnectionFailure.PROMPT_FILE, detail=str(error))
        try:
            await asyncio.wait_for(call(message), self.timeout)
        except ChatProviderError as error:
            return _classify(error)
        except TimeoutError:
            # The time limit of the test.
            return ConnectionTestResult.failed(ConnectionFailure.UNREACHABLE)
        except ValueError:
            # The client refuses the address. The validator normally stops this earlier; no detail, it could repeat the address.
            return ConnectionTestResult.failed(ConnectionFailure.UNREACHABLE)
        return ConnectionTestResult.ok()


def _classify(error: ChatProviderError) -> ConnectionTestResult:
    if error.kind in (ChatFailureKind.UNREACHABLE, ChatFailureKind.TIMED_OUT):
        return ConnectionTestResult.failed(ConnectionFailure.UNREACHABLE)
    if error.kind == ChatFailureKind.HTTP:
        if error.status_code in (401, 403):
            return ConnectionTestResult.failed(ConnectionFailure.KEY_REFUSED, error.status_code)
        if error.status_code in (400, 404):
            return ConnectionTestResult.failed(ConnectionFailure.MODEL_UNKNOWN, error.status_code)
        return ConnectionTestResult.failed(ConnectionFailure.PROVIDER_ERROR, error.status_code)
    return ConnectionTestResult.failed(ConnectionFailure.INVALID_RESPONSE)

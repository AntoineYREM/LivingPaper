"""Passing failures are tried again after 2, 5 then 10 seconds; the others are raised at once (RetryingChatModelTests in .NET)."""

import asyncio
import logging
from collections.abc import AsyncIterator

import pytest

from livingpaper.application.chat_models import (
    ChatFailureKind,
    ChatMessage,
    ChatProviderError,
    SearchTool,
    ToolReply,
    UsageMeter,
)
from livingpaper.infrastructure.retrying_chat_model import DEFAULT_DELAYS, RetryingChatModel, RetryingEmbeddingModel

MESSAGES = [ChatMessage("user", "The text of the book.")]


class Flaky:
    def __init__(self, *failures: Exception) -> None:
        self.failures = list(failures)
        self.calls: list[tuple[list[ChatMessage], UsageMeter | None]] = []

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        self.calls.append((messages, usage))
        if self.failures:
            raise self.failures.pop(0)
        return "reply"

    async def answer_or_search(self, messages: list[ChatMessage], tool: SearchTool, usage: UsageMeter | None = None) -> ToolReply:
        return ToolReply(text=await self.complete(messages, usage))

    async def stream(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> AsyncIterator[str]:
        """Each try fails at the start, or after one piece when the failure is a pair (error, True)."""
        self.calls.append((messages, usage))
        failure = self.failures.pop(0) if self.failures else None
        if isinstance(failure, tuple):
            yield "Hel"
            raise failure[0]
        if failure is not None:
            raise failure
        yield "Hel"
        yield "lo"


def streamed(inner: Flaky) -> tuple[list[str], Exception | None, list[float]]:
    waits: list[float] = []
    pieces: list[str] = []

    async def wait(delay: float) -> None:
        waits.append(delay)

    async def read() -> None:
        async for piece in RetryingChatModel(inner, wait=wait).stream(MESSAGES):
            pieces.append(piece)

    try:
        asyncio.run(read())
    except ChatProviderError as error:
        return pieces, error, waits
    return pieces, None, waits


def retried(inner: Flaky, usage: UsageMeter | None = None) -> tuple[str | Exception, list[float]]:
    waits: list[float] = []

    async def wait(delay: float) -> None:
        waits.append(delay)

    async def call() -> str:
        return await RetryingChatModel(inner, wait=wait).complete(MESSAGES, usage)

    try:
        return asyncio.run(call()), waits
    except Exception as error:
        return error, waits


def http(status: int) -> ChatProviderError:
    return ChatProviderError(ChatFailureKind.HTTP, "failed", status)


def test_the_delays_are_two_five_and_ten_seconds() -> None:
    assert DEFAULT_DELAYS == (2.0, 5.0, 10.0)


def test_a_first_try_that_succeeds_waits_for_nothing_and_passes_the_messages_and_the_meter() -> None:
    inner, meter = Flaky(), UsageMeter()

    assert retried(inner, meter) == ("reply", [])
    assert inner.calls == [(MESSAGES, meter)]


def test_a_passing_failure_is_tried_again() -> None:
    inner = Flaky(http(503))

    assert retried(inner) == ("reply", [2.0])
    assert len(inner.calls) == 2


def test_after_three_retries_the_last_failure_is_raised() -> None:
    last = http(502)
    inner = Flaky(http(503), http(503), http(503), last)

    assert retried(inner) == (last, [2.0, 5.0, 10.0])
    assert len(inner.calls) == 4


@pytest.mark.parametrize("status", [408, 429, 500, 503])
def test_the_passing_http_statuses_are_retried(status: int) -> None:
    assert retried(Flaky(http(status)))[0] == "reply"


@pytest.mark.parametrize(
    "kind", [ChatFailureKind.UNREACHABLE, ChatFailureKind.TIMED_OUT, ChatFailureKind.STREAM_CUT, ChatFailureKind.EMPTY_REPLY]
)
def test_the_network_a_time_limit_a_cut_and_an_empty_reply_are_retried(kind: ChatFailureKind) -> None:
    assert retried(Flaky(ChatProviderError(kind, "failed")))[0] == "reply"


@pytest.mark.parametrize(
    "failure",
    [
        http(400),
        http(401),
        http(403),
        http(404),
        ChatProviderError(ChatFailureKind.CONTENT_FILTERED, "filtered"),
        ChatProviderError(ChatFailureKind.INVALID_RESPONSE, "unreadable"),
        RuntimeError("not from the provider"),
    ],
)
def test_a_refusal_a_filter_an_unreadable_answer_or_a_bug_is_raised_at_once(failure: Exception) -> None:
    inner = Flaky(failure)

    assert retried(inner) == (failure, [])
    assert len(inner.calls) == 1


def test_each_retry_is_logged_with_the_kind_and_the_status_but_no_text(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        retried(Flaky(http(503)))

    [record] = caplog.records
    assert "Http" in record.getMessage() and "503" in record.getMessage()
    assert "book" not in record.getMessage()


def test_the_embeddings_are_retried_the_same_way() -> None:
    class FlakyVectors:
        def __init__(self) -> None:
            self.calls = 0

        async def embed(self, texts: list[str], usage: UsageMeter | None = None) -> list[list[float]]:
            self.calls += 1
            if self.calls == 1:
                raise http(429)
            return [[1.0]]

    waits: list[float] = []

    async def wait(delay: float) -> None:
        waits.append(delay)

    inner = FlakyVectors()

    assert asyncio.run(RetryingEmbeddingModel(inner, wait=wait).embed(["a"])) == [[1.0]]
    assert (inner.calls, waits) == (2, [2.0])


def test_a_stream_that_fails_before_its_first_piece_is_tried_again() -> None:
    inner = Flaky(http(503), ChatProviderError(ChatFailureKind.STREAM_CUT, "cut"))

    assert streamed(inner) == (["Hel", "lo"], None, [2.0, 5.0])


def test_a_stream_that_fails_after_a_piece_is_not_tried_again_so_two_replies_are_never_glued() -> None:
    cut = ChatProviderError(ChatFailureKind.STREAM_CUT, "cut")
    inner = Flaky((cut, True))  # type: ignore[arg-type]

    assert streamed(inner) == (["Hel"], cut, [])
    assert len(inner.calls) == 1


def test_a_stream_refused_for_good_is_not_tried_again() -> None:
    inner = Flaky(http(401))

    pieces, error, waits = streamed(inner)
    assert (pieces, waits, len(inner.calls)) == ([], [], 1) and isinstance(error, ChatProviderError)

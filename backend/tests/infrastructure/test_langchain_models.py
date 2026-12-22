"""The LangChain adapters against a fake OpenAI-compatible server in memory: the real client code runs, no provider is reached."""

import asyncio
import json
from collections.abc import Callable
from typing import Any
from unittest.mock import patch

import httpx2
import pytest

from livingpaper.application.chat_models import (
    ChatFailureKind,
    ChatMessage,
    ChatProviderError,
    SearchTool,
    ToolReply,
    UsageMeter,
)
from livingpaper.domain.providers import LlmProvider
from livingpaper.infrastructure import langchain_models
from livingpaper.infrastructure.langchain_models import LangChainChatModel, LangChainEmbeddingModel
from livingpaper.infrastructure.retrying_chat_model import RetryingChatModel

KEY = "sk-secret"
PROVIDER = LlmProvider("m", "Test", "https://llm.example/v1", KEY, "gpt-test")


def served(handle: Callable[[httpx2.Request], httpx2.Response]) -> object:
    return patch.object(
        langchain_models,
        "_http_client",
        lambda timeout: httpx2.AsyncClient(transport=httpx2.MockTransport(handle), follow_redirects=False),
    )


def completion(text: str | None, finish: str = "stop") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "c1",
            "object": "chat.completion",
            "created": 1,
            "model": "gpt-test",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
        },
    )


def complete(handle: Callable[[httpx2.Request], httpx2.Response]) -> str:
    with served(handle):  # type: ignore[attr-defined]
        return asyncio.run(
            LangChainChatModel(PROVIDER).complete([ChatMessage("system", "Be brief."), ChatMessage("user", "ping")])
        )


def test_a_chat_call_sends_the_messages_with_the_key_and_gives_the_reply() -> None:
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return completion("pong")

    assert complete(handle) == "pong"
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "https://llm.example/v1/chat/completions"
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"
    assert body["model"] == "gpt-test" and [m["role"] for m in body["messages"]] == ["system", "user"]


@pytest.mark.parametrize(
    ("answer", "kind", "status"),
    [
        (httpx2.Response(401, text=f"bad key {KEY}"), ChatFailureKind.HTTP, 401),
        (httpx2.Response(404), ChatFailureKind.HTTP, 404),
        (httpx2.Response(503), ChatFailureKind.HTTP, 503),
        (httpx2.Response(301, headers={"Location": "https://evil.example/"}), ChatFailureKind.HTTP, 301),
        (completion(""), ChatFailureKind.EMPTY_REPLY, None),
        (httpx2.Response(200, text="<html>not json</html>"), ChatFailureKind.INVALID_RESPONSE, None),
    ],
)
def test_a_failure_says_its_kind_and_status_and_never_the_key_or_the_body(
    answer: httpx2.Response, kind: ChatFailureKind, status: int | None
) -> None:
    with pytest.raises(ChatProviderError) as raised:
        complete(lambda request: answer)

    assert (raised.value.kind, raised.value.status_code) == (kind, status)
    assert KEY not in str(raised.value) and "llm.example" not in str(raised.value)


def test_a_provider_that_cannot_be_reached_is_unreachable_and_transient() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    with pytest.raises(ChatProviderError) as raised:
        complete(refuse)

    assert raised.value.kind == ChatFailureKind.UNREACHABLE and raised.value.is_transient


def test_an_address_that_is_not_http_is_refused_before_any_call() -> None:
    with pytest.raises(ValueError, match="absolute http"):
        LangChainChatModel(LlmProvider("m", "x", "ftp://user:pw@x/v1", KEY, "m"))


def embed(handle: Callable[[httpx2.Request], httpx2.Response], texts: list[str]) -> list[list[float]]:
    with served(handle):  # type: ignore[attr-defined]
        return asyncio.run(LangChainEmbeddingModel(PROVIDER).embed(texts))


def vectors(*rows: list[float]) -> httpx2.Response:
    data = [{"object": "embedding", "index": i, "embedding": row} for i, row in enumerate(rows)]
    return httpx2.Response(
        200, json={"object": "list", "data": data, "model": "bge", "usage": {"prompt_tokens": 2, "total_tokens": 2}}
    )


def test_an_embedding_call_sends_the_texts_themselves_and_gives_one_vector_each() -> None:
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return vectors([0.1, 0.2], [0.3, 0.4])

    assert embed(handle, ["one", "two"]) == [[0.1, 0.2], [0.3, 0.4]]
    assert json.loads(seen[0].content)["input"] == ["one", "two"]
    assert embed(handle, []) == [] and len(seen) == 1


@pytest.mark.parametrize(
    ("answer", "texts"),
    [(vectors([0.0, 0.0]), ["one"]), (vectors([0.1, 0.2], [0.3]), ["one", "two"]), (vectors([0.1]), ["one", "two"])],
)
def test_vectors_that_cannot_be_used_are_an_invalid_response(answer: httpx2.Response, texts: list[str]) -> None:
    with pytest.raises(ChatProviderError) as raised:
        embed(lambda request: answer, texts)

    assert raised.value.kind == ChatFailureKind.INVALID_RESPONSE


def test_the_tokens_of_an_embedding_call_are_added_to_the_meter_as_input() -> None:
    meter = UsageMeter()
    with served(lambda request: vectors([0.1, 0.2])):  # type: ignore[attr-defined]
        asyncio.run(LangChainEmbeddingModel(PROVIDER).embed(["one"], meter))

    assert (meter.input_tokens, meter.cached_input_tokens, meter.output_tokens) == (2, 0, 0)


def test_the_tokens_reported_by_the_provider_are_added_to_the_meter() -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        reply = completion("pong")
        body = json.loads(reply.content)
        body["usage"] = {
            "prompt_tokens": 30,
            "completion_tokens": 7,
            "total_tokens": 37,
            "prompt_tokens_details": {"cached_tokens": 10},
        }
        return httpx2.Response(200, json=body)

    meter = UsageMeter()
    with served(handle):  # type: ignore[attr-defined]
        for _ in range(2):
            asyncio.run(LangChainChatModel(PROVIDER).complete([ChatMessage("user", "ping")], meter))

    assert (meter.input_tokens, meter.cached_input_tokens, meter.output_tokens) == (60, 20, 14)


def test_the_factory_retries_passing_failures_unless_told_not_to() -> None:
    factory = langchain_models.LangChainChatModelFactory()

    assert isinstance(factory.create(PROVIDER), RetryingChatModel)
    assert isinstance(factory.create(PROVIDER, retry_passing_failures=False), LangChainChatModel)


# ---- The reply piece by piece, and the tool (the chat) ----


def events(*chunks: dict[str, object], done: bool = True) -> httpx2.Response:
    lines = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
    if done:
        lines.append("data: [DONE]\n\n")
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content="".join(lines).encode())


def piece(text: str | None = None, finish: str | None = None, usage: dict[str, int] | None = None) -> dict[str, object]:
    delta = {} if text is None else {"content": text}
    choices = [] if usage is not None else [{"index": 0, "delta": delta, "finish_reason": finish}]
    chunk: dict[str, object] = {
        "id": "c1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "gpt-test",
        "choices": choices,
    }
    if usage is not None:
        chunk["usage"] = usage
    return chunk


def stream(answer: httpx2.Response, usage: UsageMeter | None = None) -> tuple[list[str], ChatProviderError | None]:
    pieces: list[str] = []

    async def read() -> None:
        async for text in LangChainChatModel(PROVIDER).stream([ChatMessage("user", "Hello?")], usage):
            pieces.append(text)

    with served(lambda request: answer):  # type: ignore[attr-defined]
        try:
            asyncio.run(read())
        except ChatProviderError as error:
            return pieces, error
    return pieces, None


def test_a_reply_comes_piece_by_piece_with_its_tokens() -> None:
    meter = UsageMeter()
    answer = events(
        piece("Bon"),
        piece("jour."),
        piece(finish="stop"),
        piece(usage={"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}),
    )

    assert stream(answer, meter) == (["Bon", "jour."], None)
    assert (meter.input_tokens, meter.output_tokens) == (7, 2)


def test_usage_sent_in_two_chunks_is_counted_once() -> None:
    """Groq sends the same usage in two chunks of the stream: the tokens must not be doubled."""
    meter = UsageMeter()
    usage = {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}
    answer = events(piece("Bonjour."), piece(finish="stop"), piece(usage=usage), piece(usage=usage))

    assert stream(answer, meter) == (["Bonjour."], None)
    assert (meter.input_tokens, meter.output_tokens) == (7, 2)


def test_a_stream_without_usage_estimates_the_tokens_from_the_text() -> None:
    meter = UsageMeter()
    answer = events(piece("Bonjour."), piece(finish="stop"))

    assert stream(answer, meter) == (["Bonjour."], None)
    assert meter.input_tokens == 2  # "Hello?" is 6 letters
    assert meter.output_tokens == 2  # "Bonjour." is 8 letters


def test_a_complete_call_without_usage_estimates_the_tokens_from_the_text() -> None:
    meter = UsageMeter()

    def handle(request: httpx2.Request) -> httpx2.Response:
        body = {
            "id": "c1",
            "object": "chat.completion",
            "created": 1,
            "model": "gpt-test",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "pong"}, "finish_reason": "stop"}],
        }
        return httpx2.Response(200, json=body)

    with served(handle):  # type: ignore[attr-defined]
        asyncio.run(LangChainChatModel(PROVIDER).complete([ChatMessage("user", "ping")], meter))

    assert meter.input_tokens == 1
    assert meter.output_tokens == 1


def test_an_aborted_stream_still_counts_an_estimate_when_usage_never_arrived() -> None:
    meter = UsageMeter()
    answer = events(piece("Bon"), piece("jour."), piece(finish="stop"), done=False)
    pieces: list[str] = []

    async def read() -> None:
        stream_reply: Any = LangChainChatModel(PROVIDER).stream([ChatMessage("user", "Hello?")], meter)
        pieces.append(await stream_reply.__anext__())
        await stream_reply.aclose()

    with served(lambda request: answer):  # type: ignore[attr-defined]
        asyncio.run(read())

    assert pieces == ["Bon"]
    assert meter.input_tokens == 2
    assert meter.output_tokens == 1


@pytest.mark.parametrize(
    ("answer", "kind"),
    [
        (events(piece("Bon"), done=False), ChatFailureKind.STREAM_CUT),
        (events(piece("Some words"), piece(finish="content_filter")), ChatFailureKind.CONTENT_FILTERED),
        (events(piece(finish="stop")), ChatFailureKind.EMPTY_REPLY),
        (httpx2.Response(401, json={"error": {"message": f"bad key {KEY}"}}), ChatFailureKind.HTTP),
    ],
)
def test_a_reply_that_stops_wrongly_raises_what_happened(answer: httpx2.Response, kind: ChatFailureKind) -> None:
    _, error = stream(answer)

    assert error is not None and error.kind == kind and KEY not in str(error)


def answer_or_search(answer: httpx2.Response, seen: list[httpx2.Request]) -> ToolReply:
    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return answer

    with served(handle):  # type: ignore[attr-defined]
        return asyncio.run(
            LangChainChatModel(PROVIDER).answer_or_search(
                [ChatMessage("user", "Who is Rodolphe?")], SearchTool("search_passages", "Searches the book.")
            )
        )


def test_the_model_given_the_tool_may_ask_to_search() -> None:
    seen: list[httpx2.Request] = []
    call = {"id": "t1", "type": "function", "function": {"name": "search_passages", "arguments": '{"query": "Rodolphe"}'}}
    answer = httpx2.Response(
        200,
        json={
            "id": "c1",
            "object": "chat.completion",
            "created": 1,
            "model": "gpt-test",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                    "finish_reason": "tool_calls",
                }
            ],
        },
    )

    assert answer_or_search(answer, seen) == ToolReply(query="Rodolphe")
    tools = json.loads(seen[0].content)["tools"]
    assert tools[0]["function"]["name"] == "search_passages" and tools[0]["function"]["description"] == "Searches the book."


def test_the_model_given_the_tool_may_answer_at_once() -> None:
    assert answer_or_search(completion("Hello, reader."), []) == ToolReply(text="Hello, reader.")


# ---- The connections to the providers ----


def test_the_models_made_on_one_loop_share_one_http_client_which_is_closed_at_the_end() -> None:
    async def scenario() -> tuple[bool, bool, bool]:
        first = langchain_models._http_client(30.0)
        second = langchain_models._http_client(30.0)
        await langchain_models.close_http_clients()
        third = langchain_models._http_client(30.0)
        shared = first is second
        closed = first.is_closed
        await langchain_models.close_http_clients()
        return shared, closed, third is not first

    shared, closed, renewed = asyncio.run(scenario())

    assert shared and closed and renewed


def test_each_loop_has_its_own_http_client() -> None:
    async def make() -> httpx2.AsyncClient:
        client = langchain_models._http_client(30.0)
        await langchain_models.close_http_clients()
        return client

    assert asyncio.run(make()) is not asyncio.run(make())

"""GET {base}/models (the .NET OpenAiCompatibleModelCatalogTests), with a fake server in memory: no test reaches a provider."""

import asyncio
import json
from decimal import Decimal

import httpx2
import pytest

from livingpaper.application.connections import ConnectionFailure, ModelListResult
from livingpaper.domain.providers import ModelKind
from livingpaper.infrastructure.model_catalog import OpenAiCompatibleModelCatalog

KEY = "sk-secret"


def catalog(answers: dict[str, httpx2.Response], seen: list[httpx2.Request] | None = None) -> OpenAiCompatibleModelCatalog:
    def handle(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append(request)
        return answers.get(request.url.path, httpx2.Response(404))

    return OpenAiCompatibleModelCatalog(transport=httpx2.MockTransport(handle))


def listing(base: str, *answers: tuple[str, httpx2.Response]) -> ModelListResult:
    return asyncio.run(catalog(dict(answers)).list_models(base, KEY))


def test_the_list_is_read_with_the_key_and_the_path_is_added_after_the_last_segment() -> None:
    seen: list[httpx2.Request] = []
    answer = httpx2.Response(200, json={"data": [{"id": "gpt-5"}, {"id": "gpt-5"}, {"id": ""}, {"id": "o4"}]})

    for base in ("https://api.example.com/v1", "https://api.example.com/v1/"):
        result = asyncio.run(catalog({"/v1/models": answer}, seen).list_models(base, KEY))
        assert [model.id for model in result.models] == ["gpt-5", "o4"]
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"


def test_what_openrouter_says_of_a_model_is_kept_and_its_embedding_models_are_read_apart() -> None:
    models = {
        "data": [
            {
                "id": "openai/gpt-5-mini",
                "name": "OpenAI: GPT-5 mini",
                "context_length": 400000,
                "pricing": {"prompt": "0.00000025", "completion": "0.000002"},
                "architecture": {"output_modalities": ["text"]},
            },
            {"id": "image-only", "architecture": {"output_modalities": ["image"]}},
            {"id": "free", "pricing": {"prompt": "0", "completion": "0"}, "architecture": {"output_modalities": ["text"]}},
        ]
    }
    embeddings = {"data": [{"id": "baai/bge-m3", "context_length": 8192}, {"id": "openai/gpt-5-mini"}]}

    result = listing(
        "https://openrouter.ai/api/v1",
        ("/api/v1/models", httpx2.Response(200, json=models)),
        ("/api/v1/embeddings/models", httpx2.Response(200, json=embeddings)),
    )

    first, free, bge = result.models
    assert (first.label, first.kind, first.context) == ("OpenAI: GPT-5 mini", ModelKind.CHAT, 400_000)
    assert (first.input_price, first.output_price) == (Decimal("0.25"), Decimal("2"))
    assert (free.id, free.input_price) == ("free", Decimal(0))
    assert (bge.id, bge.kind) == ("baai/bge-m3", ModelKind.EMBEDDING)


@pytest.mark.parametrize(
    ("status", "failure"),
    [
        (401, ConnectionFailure.KEY_REFUSED),
        (403, ConnectionFailure.KEY_REFUSED),
        (404, ConnectionFailure.NO_MODEL_LIST),
        (405, ConnectionFailure.NO_MODEL_LIST),
        (501, ConnectionFailure.NO_MODEL_LIST),
        (500, ConnectionFailure.PROVIDER_ERROR),
        (302, ConnectionFailure.PROVIDER_ERROR),
    ],
)
def test_an_error_status_says_what_to_fix_and_never_reads_the_body(status: int, failure: ConnectionFailure) -> None:
    answer = httpx2.Response(status, text=f"echo {KEY}", headers={"Location": "https://elsewhere.example/"})

    result = listing("https://api.example.com/v1", ("/v1/models", answer))

    assert (result.failure, result.http_status) == (failure, status)
    assert KEY not in repr(result)


@pytest.mark.parametrize("body", [b"not json", b'{"object": "list"}', b'{"data": []}', b"[1, 2]", b'{"data": [{"name": "x"}]}'])
def test_an_answer_that_is_no_list_means_a_model_is_typed(body: bytes) -> None:
    result = listing("http://localhost:11434/v1", ("/v1/models", httpx2.Response(200, content=body)))

    assert result.failure == ConnectionFailure.NO_MODEL_LIST


def test_nothing_answering_or_an_address_that_is_not_http_is_unreachable() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    down = OpenAiCompatibleModelCatalog(transport=httpx2.MockTransport(refuse))

    assert asyncio.run(down.list_models("http://localhost:1/v1", "")).failure == ConnectionFailure.UNREACHABLE
    assert asyncio.run(down.list_models("ftp://x/v1", "")).failure == ConnectionFailure.UNREACHABLE
    assert asyncio.run(down.list_models("http://x/v1", "a\nb")).failure == ConnectionFailure.UNREACHABLE


def test_a_list_far_too_big_is_not_a_list() -> None:
    huge = json.dumps({"data": [{"id": "m", "description": "x" * (9 * 1024 * 1024)}]}).encode()

    assert (
        listing("https://a.example/v1", ("/v1/models", httpx2.Response(200, content=huge))).failure
        == ConnectionFailure.NO_MODEL_LIST
    )

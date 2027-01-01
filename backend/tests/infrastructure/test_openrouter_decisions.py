"""Jev through OpenRouter's Decisions API, with a fake server: no test calls a real provider."""

import asyncio
import json
from decimal import Decimal

import httpx2
import pytest

from livingpaper.application.chat_models import ChatMessage
from livingpaper.application.reranking import Ranking, RerankError
from livingpaper.infrastructure.openrouter_decisions import OpenRouterReranker

CONVERSATION = [ChatMessage("user", "Tell me about the ball.")]
ANSWERS = {"p0": {"type": "noul", "noul": 0.9}, "p1": {"type": "refusal"}}
USAGE = {"input_tokens": 800, "output_tokens": 0, "cost": 0.0000168}


def rank(reply: httpx2.Response, seen: list[httpx2.Request] | None = None, key: str | None = "sk-or-1") -> Ranking:
    def answer(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append(request)
        return reply

    reranker = OpenRouterReranker(lambda: key, transport=httpx2.MockTransport(answer))
    return asyncio.run(reranker.rank(CONVERSATION, ["The ball.", "The letter."], ["About p0?", "About p1?"]))


def test_each_passage_is_asked_about_and_an_answer_that_is_missing_goes_last() -> None:
    seen: list[httpx2.Request] = []

    ranking = rank(httpx2.Response(200, json={"answers": ANSWERS, "usage": USAGE}), seen)

    assert ranking == Ranking([0.9, -1.0], "typesafe/jev-1.16", 800, Decimal("0.0000168"))
    assert str(seen[0].url) == "https://openrouter.ai/api/v1/decisions"
    assert seen[0].headers["Authorization"] == "Bearer sk-or-1"
    body = json.loads(seen[0].content)
    assert body["model"] == "typesafe/jev-1.16"
    assert body["state"] == {
        "conversation": [{"role": "user", "content": "Tell me about the ball."}],
        "passages": {"p0": "The ball.", "p1": "The letter."},
    }
    assert body["questions"]["p1"] == {"type": "noul", "instructions": "About p1?"}


@pytest.mark.parametrize(
    "reply",
    [
        httpx2.Response(402, json={"error": "no credit"}),
        httpx2.Response(302, headers={"Location": "http://elsewhere"}),
        httpx2.Response(200, text="not json"),
        httpx2.Response(200, json={"usage": USAGE}),
        httpx2.Response(200, json={"answers": ANSWERS, "usage": USAGE, "truncated": True}),
        httpx2.Response(200, json={"answers": {"p0": {"type": "noul", "noul": 7}}, "usage": USAGE}),
        httpx2.Response(200, json={"answers": {}, "usage": USAGE}),
    ],
)
def test_an_answer_that_cannot_be_used_is_an_error(reply: httpx2.Response) -> None:
    with pytest.raises(RerankError):
        rank(reply)


def test_without_a_key_it_is_not_ready_and_calls_nothing() -> None:
    assert not OpenRouterReranker(lambda: None).ready()
    assert OpenRouterReranker(lambda: "sk-or-1").ready()
    with pytest.raises(RerankError):
        rank(httpx2.Response(200, json={}), key=None)

"""PAPER-148: the OpenAI moderation adapter, against a fake server. No test calls OpenAI."""

import asyncio
import logging

import httpx2
import pytest

from livingpaper.application.moderation import Judgement
from livingpaper.infrastructure.openai_moderation import OpenAiModeration

KEY = "sk-test-moderation-key-not-a-secret"
TEXT = "the-secret-visitor-sentence-xyz"


def categories(**flags: bool) -> dict[str, bool]:
    names = (
        "harassment",
        "harassment/threatening",
        "hate",
        "hate/threatening",
        "illicit",
        "illicit/violent",
        "self-harm",
        "self-harm/intent",
        "self-harm/instructions",
        "sexual",
        "sexual/minors",
        "violence",
        "violence/graphic",
    )
    return {name: flags.get(name, False) for name in names}


def payload(flagged: dict[str, bool]) -> dict[str, object]:
    return {
        "id": "modr-1",
        "model": "omni-moderation-latest",
        "results": [{"flagged": any(flagged.values()), "categories": flagged}],
    }


def moderator(handle: object, key: str | None = KEY) -> OpenAiModeration:
    return OpenAiModeration(lambda: key, transport=httpx2.MockTransport(handle), timeout=2.0)  # type: ignore[arg-type]


def test_a_blocking_category_blocks_and_the_request_goes_to_moderations() -> None:
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=payload(categories(**{"self-harm": True})))

    result = asyncio.run(moderator(handle).judge(TEXT))

    assert result == Judgement(blocked=True, categories=("self-harm",), failed=False)
    assert str(seen[0].url) == "https://api.openai.com/v1/moderations"
    assert seen[0].headers["Authorization"] == f"Bearer {KEY}"
    assert TEXT.encode() in seen[0].content


def test_a_non_blocking_flag_is_allowed() -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        _ = request
        return httpx2.Response(200, json=payload(categories(sexual=True, violence=True)))

    result = asyncio.run(moderator(handle).judge("a rude joke"))

    assert result.blocked is False
    assert result.failed is False


def test_a_redirect_is_not_followed_and_the_call_fails() -> None:
    seen: list[str] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(str(request.url))
        return httpx2.Response(302, headers={"Location": "https://elsewhere.example/v1/moderations"})

    result = asyncio.run(moderator(handle).judge(TEXT))

    assert result.failed is True
    assert result.blocked is False
    assert seen == ["https://api.openai.com/v1/moderations"]


def test_a_timeout_or_a_bad_reply_fails_without_blocking() -> None:
    def timeout(request: httpx2.Request) -> httpx2.Response:
        _ = request
        raise httpx2.TimeoutException("slow")

    def bad(request: httpx2.Request) -> httpx2.Response:
        _ = request
        return httpx2.Response(200, text="not-json")

    timed = asyncio.run(moderator(timeout).judge(TEXT))
    broken = asyncio.run(moderator(bad).judge(TEXT))

    assert timed.failed is True and timed.blocked is False
    assert broken.failed is True and broken.blocked is False


def test_logs_never_hold_the_key_or_the_text(caplog: pytest.LogCaptureFixture) -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        _ = request
        return httpx2.Response(503, text=f"down {KEY} {TEXT}")

    caplog.set_level(logging.DEBUG)
    result = asyncio.run(moderator(handle).judge(TEXT))

    assert result.failed is True
    assert KEY not in caplog.text
    assert TEXT not in caplog.text


def test_ready_only_when_a_key_is_given() -> None:
    assert OpenAiModeration(lambda: KEY).ready() is True
    assert OpenAiModeration(lambda: None).ready() is False
    assert OpenAiModeration(lambda: "  ").ready() is False


def test_several_texts_are_judged_in_one_request() -> None:
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(
            200,
            json={
                "id": "modr-1",
                "model": "omni-moderation-latest",
                "results": [
                    {"flagged": False, "categories": categories()},
                    {"flagged": True, "categories": categories(**{"self-harm": True})},
                ],
            },
        )

    results = asyncio.run(moderator(handle).judge_many(("a calm line", TEXT)))

    assert len(seen) == 1
    assert b"a calm line" in seen[0].content and TEXT.encode() in seen[0].content
    assert results[0] == Judgement(blocked=False, categories=(), failed=False)
    assert results[1] == Judgement(blocked=True, categories=("self-harm",), failed=False)

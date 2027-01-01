"""RAG_RERANK=jev on the site: the OpenRouter key it uses, what it costs in the budgets, and what the privacy page says."""

from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.application.character_chat import ChatEvent
from livingpaper.application.chat_models import ChatBill
from livingpaper.application.reranking import openrouter_key
from livingpaper.domain.providers import LlmSettings, ProviderAccount
from tests.web.conftest import AppFactory
from tests.web.platform_helpers import platform_app, started
from tests.web.test_conversations_and_budgets import clock, cost_rows, platform, send  # noqa: F401 - fixtures

PRIVACY = "TypeSafe"


def account(identifier: str, url: str, key: str) -> ProviderAccount:
    return ProviderAccount(identifier, identifier, url, key)


def test_the_key_is_that_of_a_provider_connected_at_the_openrouter_address() -> None:
    settings = LlmSettings()
    settings.add_account(account("a", "https://api.openai.com/v1", "sk-openai"))
    assert openrouter_key(settings) is None
    settings.add_account(account("b", "https://openrouter.ai/api/v1/", " sk-or "))
    assert openrouter_key(settings) == "sk-or"
    settings.unreadable_account_ids.add("b")
    assert openrouter_key(settings) is None


class SortingChat:
    async def reply(self, *args: Any) -> AsyncIterator[ChatEvent]:
        bill: ChatBill | None = args[5]
        assert bill is not None
        bill.rerank_model_id = "typesafe/jev-1.16"
        bill.rerank.add(800, 0, 0)
        bill.rerank_cost += Decimal("0.0002")
        yield ChatEvent("text", "Hello.")


def test_what_the_sorting_cost_is_a_line_of_its_own(platform: tuple[TestClient, FastAPI, str]) -> None:  # noqa: F811
    client, app, _ = platform
    app.state.make_character_chat = lambda *args, **kwargs: SortingChat()

    assert send(client, app, "Hello")[0] == 200

    rows = [[str(cell) for cell in row] for row in cost_rows(app)]
    line = next(row for row in rows if "rerank" in row)
    assert "typesafe/jev-1.16" in line and "800" in line
    assert any(cell.startswith("0.0002") for cell in line)


@pytest.fixture
def privacy(make_app: AppFactory, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[str]:
    monkeypatch.setenv("RAG_RERANK", request.param)
    client = started(platform_app(make_app))
    try:
        yield client.get("/privacy").text
    finally:
        client.__exit__(None, None, None)


@pytest.mark.parametrize(("privacy", "said"), [("jev", True), ("", False)], indirect=["privacy"])
def test_the_privacy_page_says_it_when_messages_are_sent_to_be_sorted(privacy: str, said: bool) -> None:
    assert (PRIVACY in privacy) is said

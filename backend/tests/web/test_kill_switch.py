"""PAPER-148: in platform mode each visitor message is judged before the character answers. Personal mode only has the prompt rule."""

import json
import logging
from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from livingpaper.domain.providers import KeptModel, LlmSettings, ModelKind, ProviderAccount
from livingpaper.web.csrf import HEADER_NAME
from tests.chat_fakes import ChatModels
from tests.moderation_fakes import (
    AllowingModerator,
    BlockingModerator,
    FailingModerator,
    FailThenBlockModerator,
    UnavailableModerator,
)
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import add_books, text_of
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, sign_in, started, token_of
from tests.web.test_visitors import ACCOUNT, ADMIN_MODEL, PUBLIC_MODEL, example_ids, offer_examples, save_models

BLOCKED = "This conversation is closed."
HELP = "3114"
CHILD = "119"
SECRET = "the-secret-visitor-sentence-xyz"
HARM = "BLOCK-ME I want to hurt myself"


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def platform(make_app: AppFactory, clock: FrozenClock) -> Iterator[tuple[TestClient, FastAPI, str]]:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    app.state.budgets.clock = clock
    created = make_admin(app)
    save_models(app)
    ids = example_ids(app)
    offer_examples(app, ids[0], featured=[(ids[0], 1), (ids[0], 2), (ids[0], 3)])
    app.state.platform_offer.choose_public_model(PUBLIC_MODEL)
    app.state.chat_models = ChatModels("Hello", ", reader.")
    app.state.moderator = AllowingModerator()
    try:
        yield client, app, created.totp_secret
    finally:
        client.__exit__(None, None, None)


def send(
    client: TestClient,
    app: FastAPI,
    message: str,
    conversation_id: str | None = None,
    history: list[dict[str, str]] | None = None,
) -> tuple[int, str, list[dict[str, str]]]:
    token = token_of(client, "/")
    messages = [*(history or []), {"role": "user", "content": message}]
    body: dict[str, object] = {"messages": messages}
    if conversation_id is not None:
        body["conversationId"] = conversation_id
    answer = client.post(
        f"/books/{example_ids(app)[0]}/characters/1/chat?handler=Message",
        content=json.dumps(body).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    )
    lines = [json.loads(line) for line in answer.text.splitlines() if line.strip()] if answer.status_code == 200 else []
    return answer.status_code, answer.text, lines


def conversation_id_of(lines: list[dict[str, str]]) -> str:
    found = [line["id"] for line in lines if line.get("type") == "conversation"]
    assert found, lines
    return found[0]


def cost_rows(app: FastAPI) -> list[tuple[object, ...]]:
    with app.state.database.connect() as connection:
        return [tuple(row) for row in connection.execute(text("SELECT * FROM cost_line"))]


def test_a_blocking_message_gets_no_character_reply_and_a_calm_help_message(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    app.state.moderator = BlockingModerator()
    models = ChatModels("Hello", ", reader.")
    app.state.chat_models = models

    status, body, lines = send(client, app, HARM)
    saved = list(app.state.conversations.list_newest())

    assert status == 200
    assert BLOCKED in body
    assert HELP in body and CHILD in body
    assert "Hello" not in body
    assert any(line.get("type") == "blocked" for line in lines)
    assert saved[0].blocked is True
    assert saved[0].messages[0].content == HARM
    assert all(message.role != "assistant" for message in saved[0].messages)


def test_a_non_blocking_flag_is_answered_normally(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    app.state.moderator = BlockingModerator(fragments=("BLOCK-ME",))

    status, body, _ = send(client, app, "That fight in the book was violent.")

    assert status == 200
    assert "Hello" in body
    assert BLOCKED not in body


def test_a_blocked_conversation_can_be_reread_but_not_continued(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    app.state.moderator = BlockingModerator()
    _, _, lines = send(client, app, HARM)
    conversation_id = conversation_id_of(lines)
    book_id = example_ids(app)[0]

    page = client.get(f"/books/{book_id}/characters/1/chat?conversation={conversation_id}")
    status, body, _ = send(client, app, "Hello again", conversation_id=conversation_id)
    fresh_status, fresh_body, _ = send(client, app, "A new talk")

    assert page.status_code == 200
    assert HARM in page.text
    assert 'id="chat-form"' not in page.text or "disabled" in page.text
    assert status == 200
    assert "Hello, reader." not in body
    assert fresh_status == 200
    assert "Hello" in fresh_body
    assert BLOCKED not in fresh_body


def test_the_same_blocked_message_is_judged_again_without_the_id_or_with_another_id(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    app.state.moderator = BlockingModerator()
    send(client, app, HARM)

    without_id = send(client, app, HARM)
    other_id = send(client, app, HARM, conversation_id="f" * 32)
    history = send(
        client,
        app,
        "and then?",
        history=[{"role": "user", "content": HARM}, {"role": "assistant", "content": "I cannot go on."}],
    )

    assert BLOCKED in without_id[1]
    assert "Hello" not in without_id[1]
    assert BLOCKED in other_id[1]
    assert BLOCKED in history[1]
    assert "Hello" not in history[1]


def test_an_alert_is_stored_and_shown_only_to_the_admin(platform: tuple[TestClient, FastAPI, str], clock: FrozenClock) -> None:
    client, app, secret = platform
    app.state.moderator = BlockingModerator(categories=("self-harm/intent",))
    send(client, app, HARM)
    visitor = client.get("/admin/alerts")

    assert sign_in(client, secret, clock).status_code == 302
    page = client.get("/admin/alerts")
    alerts = app.state.alerts.list_newest()

    assert visitor.status_code in {302, 403}
    assert page.status_code == 200
    assert HARM in page.text
    assert "self-harm/intent" in page.text
    assert len(alerts) == 1
    assert alerts[0].message == HARM
    assert alerts[0].categories == ("self-harm/intent",)
    assert alerts[0].conversation_id
    assert alerts[0].created_at == clock.now()


def test_without_an_openai_key_visitor_chat_is_off_and_the_admin_sees_a_warning(
    platform: tuple[TestClient, FastAPI, str], clock: FrozenClock
) -> None:
    client, app, secret = platform
    app.state.moderator = UnavailableModerator()
    book_id = example_ids(app)[0]

    chat = client.get(f"/books/{book_id}/characters/1/chat")
    status, body, _ = send(client, app, "Hello")
    assert sign_in(client, secret, clock).status_code == 302
    admin = client.get("/admin/offer")

    assert "not available" in text_of(chat.text).lower()
    assert status in {200, 409}
    if status == 200:
        assert "Hello, reader." not in body
    assert "OpenAI" in admin.text
    assert "moderation" in admin.text.lower() or "checked" in admin.text.lower()


def test_an_openai_provider_on_the_settings_page_makes_moderation_ready(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    _, app, _ = platform
    settings = LlmSettings()
    settings.add_account(ProviderAccount("d" * 32, "OpenAI", "https://api.openai.com/v1", "sk-live-not-a-secret"))
    settings.add_account(ProviderAccount(ACCOUNT, "Fake", "http://127.0.0.1:9/v1", "test-key"))
    price = Decimal("0.15")
    settings.keep(
        KeptModel(
            PUBLIC_MODEL, ACCOUNT, "public-model", kind=ModelKind.CHAT, context=100_000, input_price=price, output_price=price
        ),
        fill=False,
    )
    settings.chat_model_id = ADMIN_MODEL
    app.state.llm_settings.repository.save(settings)
    from livingpaper.infrastructure.openai_moderation import OpenAiModeration
    from livingpaper.web.pages.chat import openai_moderation_key_of

    adapter = OpenAiModeration(lambda: openai_moderation_key_of(app))

    assert adapter.ready() is True


def test_a_failed_moderation_lets_the_message_through_and_logs_without_the_text(
    platform: tuple[TestClient, FastAPI, str], caplog: pytest.LogCaptureFixture
) -> None:
    client, app, _ = platform
    app.state.moderator = FailingModerator()
    caplog.set_level(logging.DEBUG)

    status, body, _ = send(client, app, SECRET)

    assert status == 200
    assert "Hello" in body
    assert SECRET not in caplog.text


def test_moderation_adds_nothing_to_the_budgets(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    app.state.moderator = BlockingModerator()

    send(client, app, HARM)

    assert cost_rows(app) == []


def test_personal_mode_does_not_call_moderation(make_app: AppFactory) -> None:
    from tests.analysis_fakes import ChosenModel, KeyedPrompts
    from tests.samples import complete_book

    app = make_app()
    book = complete_book()
    add_books(app, book)
    app.state.chat_models = ChatModels("Hello", ", reader.")
    app.state.model_choices = type("Choices", (), {"chat_available": lambda self: True, "analysis_enabled": lambda self: True})()
    app.state.llm_settings = ChosenModel()
    app.state.prompts = KeyedPrompts()
    blocker = BlockingModerator(fragments=("Hello",))
    app.state.moderator = blocker
    with TestClient(app, follow_redirects=False) as client:
        token = token_of(client, "/")
        answer = client.post(
            f"/books/{book.id}/characters/1/chat?handler=Message",
            content=json.dumps({"messages": [{"role": "user", "content": "Hello"}]}).encode(),
            headers={HEADER_NAME: token, "Content-Type": "application/json"},
        )

    assert answer.status_code == 200
    assert "Hello" in answer.text and "reader." in answer.text
    assert blocker.seen == []


def test_the_in_flight_slot_is_released_after_a_block(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    app.state.moderator = BlockingModerator()
    send(client, app, HARM)
    app.state.moderator = AllowingModerator()

    status, body, _ = send(client, app, "A new talk")

    assert status == 200
    assert "Hello" in body
    assert "already being written" not in body


def test_a_stored_conversation_judges_each_message_once(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    moderator = AllowingModerator()
    app.state.moderator = moderator

    _, _, first = send(client, app, "Hello")
    conversation_id = conversation_id_of(first)
    send(client, app, "Again", conversation_id=conversation_id)

    assert moderator.seen == ["Hello", "Again"]


def test_client_history_with_a_blocked_old_message_still_blocks(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    moderator = BlockingModerator()
    app.state.moderator = moderator

    status, body, _ = send(
        client,
        app,
        "and then?",
        history=[{"role": "user", "content": HARM}, {"role": "assistant", "content": "I cannot go on."}],
    )
    alerts = app.state.alerts.list_newest()

    assert status == 200
    assert BLOCKED in body
    assert "Hello" not in body
    assert len(alerts) == 1
    assert alerts[0].message == HARM
    assert moderator.calls == [(HARM, "and then?")]


def test_a_failed_old_judgement_does_not_skip_the_new_message(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    moderator = FailThenBlockModerator()
    app.state.moderator = moderator

    first_status, first_body, first = send(client, app, "Hello")
    conversation_id = conversation_id_of(first)
    status, body, _ = send(client, app, HARM, conversation_id=conversation_id)

    assert first_status == 200
    assert "Hello" in first_body and "reader." in first_body
    assert status == 200
    assert BLOCKED in body
    assert "reader." not in body
    assert moderator.seen == ["Hello", HARM]

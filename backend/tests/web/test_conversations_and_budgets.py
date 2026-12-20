"""PAPER-146 and PAPER-147 together: stored conversations, costs, budgets, and a calm refusal that leaves both intact."""

import json
from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from livingpaper.web.csrf import HEADER_NAME
from tests.chat_fakes import ChatModels
from tests.web.conftest import AppFactory
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, sign_in, started, token_of
from tests.web.test_visitors import PUBLIC_MODEL, example_ids, offer_examples, save_models

RESTING = "The characters are resting for today. Come back tomorrow."
RATE = "Too many messages for now. Please wait a little and try again."
SECRET = "the-secret-visitor-sentence-xyz"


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
    try:
        yield client, app, created.totp_secret
    finally:
        client.__exit__(None, None, None)


def send(
    client: TestClient,
    app: FastAPI,
    text: str,
    conversation_id: str | None = None,
) -> tuple[int, str, list[dict[str, str]]]:
    token = token_of(client, "/")
    body: dict[str, object] = {"messages": [{"role": "user", "content": text}]}
    if conversation_id is not None:
        body["conversationId"] = conversation_id
    book_id = example_ids(app)[0]
    answer = client.post(
        f"/books/{book_id}/characters/1/chat?handler=Message",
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


def test_an_admitted_visitor_message_is_stored_with_its_cost(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform

    status, body, lines = send(client, app, SECRET)
    saved = list(app.state.conversations.list_newest())
    rows = cost_rows(app)

    assert status == 200
    assert "Hello" in body
    assert len(saved) == 1
    assert saved[0].messages[0].content == SECRET
    assert conversation_id_of(lines) == saved[0].id
    assert rows
    dumped = json.dumps([[str(cell) for cell in row] for row in rows])
    assert SECRET not in dumped


def test_a_budget_refusal_does_not_store_the_message_or_change_the_conversation(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    app.state.budgets.save_limits(site_per_day=Decimal("1"), visitor_per_day=Decimal("0.000001"), messages_per_hour=60)
    _, _, first = send(client, app, "Hello")
    conversation_id = conversation_id_of(first)
    before = app.state.conversations.get(conversation_id)
    costs_before = cost_rows(app)

    status, body, lines = send(client, app, "Again", conversation_id=conversation_id)
    after = app.state.conversations.get(conversation_id)
    home = client.get("/")

    assert status == 200
    assert RESTING in body
    assert not any(line.get("type") == "conversation" for line in lines)
    assert before is not None and after is not None
    assert [message.content for message in after.messages] == [message.content for message in before.messages]
    assert cost_rows(app) == costs_before
    assert home.status_code == 200


def test_a_rate_limit_refusal_does_not_store_the_refused_message(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    app.state.budgets.save_limits(site_per_day=Decimal("100"), visitor_per_day=Decimal("100"), messages_per_hour=1)
    send(client, app, "One")
    stored_before = list(app.state.conversations.list_newest())

    status, body, _ = send(client, app, "Two")
    stored_after = list(app.state.conversations.list_newest())

    assert status == 200
    assert RATE in body
    assert len(stored_before) == 1
    assert len(stored_after) == 1
    assert stored_after[0].messages[0].content == "One"


def test_after_a_calm_refusal_the_owner_can_continue_the_stored_conversation(
    platform: tuple[TestClient, FastAPI, str], clock: FrozenClock
) -> None:
    client, app, _ = platform
    app.state.budgets.save_limits(site_per_day=Decimal("1"), visitor_per_day=Decimal("0.000001"), messages_per_hour=60)
    _, _, first = send(client, app, "Hello")
    conversation_id = conversation_id_of(first)
    refused, body, _ = send(client, app, "Blocked", conversation_id=conversation_id)
    clock.advance(hours=14)
    later, later_body, _ = send(client, app, "Tomorrow", conversation_id=conversation_id)
    saved = app.state.conversations.get(conversation_id)
    page = client.get(f"/books/{example_ids(app)[0]}/characters/1/chat?conversation={conversation_id}")

    assert refused == 200
    assert RESTING in body
    assert later == 200
    assert RESTING not in later_body
    assert "Hello" in later_body
    assert saved is not None
    assert [message.content for message in saved.messages] == ["Hello", "Hello, reader.", "Tomorrow", "Hello, reader."]
    assert page.status_code == 200
    assert "Hello" in page.text


def test_deleting_a_conversation_keeps_its_cost_lines(platform: tuple[TestClient, FastAPI, str], clock: FrozenClock) -> None:
    client, app, secret = platform
    send(client, app, SECRET)
    conversation = app.state.conversations.list_newest()[0]
    costs_before = cost_rows(app)
    assert sign_in(client, secret, clock).status_code == 302
    token = token_of(client, "/admin/conversations")

    gone = client.post(
        f"/admin/conversations/{conversation.id}?handler=Delete",
        data={"__RequestVerificationToken": token},
    )

    assert gone.status_code == 302
    assert app.state.conversations.list_newest() == ()
    assert cost_rows(app) == costs_before
    assert costs_before


def test_writing_another_visitors_conversation_releases_the_reply_slot(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    _, _, first = send(client, app, "Private words")
    conversation_id = conversation_id_of(first)

    other = started(app)
    try:
        other.get("/")
        stolen, _, _ = send(other, app, "I am someone else", conversation_id=conversation_id)
        own, own_body, _ = send(other, app, "My own talk")
        again, again_body, _ = send(client, app, "Still mine", conversation_id=conversation_id)
        conversation = app.state.conversations.get(conversation_id)
    finally:
        other.__exit__(None, None, None)

    assert stolen in {403, 404}
    assert own == 200
    assert "Hello" in own_body
    assert again == 200
    assert "Hello" in again_body
    assert conversation is not None
    assert [message.content for message in conversation.messages] == [
        "Private words",
        "Hello, reader.",
        "Still mine",
        "Hello, reader.",
    ]

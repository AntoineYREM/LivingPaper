"""A signed-in teacher stays a visitor: budgets, moderation, offered books, no admin pages."""

import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.web.csrf import HEADER_NAME
from tests.chat_fakes import ChatModels
from tests.mail_fakes import RecordingMailer
from tests.moderation_fakes import UnavailableModerator
from tests.web.conftest import AppFactory
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, sign_in, started, token_of
from tests.web.teacher_helpers import (
    approve,
    attach_mail,
    request_account,
    set_password_from_invitation,
    teacher_sign_in,
)
from tests.web.test_budgets import RESTING, cost_rows
from tests.web.test_visitors import PUBLIC_MODEL, RecordingModels, example_ids, offer_examples, save_models


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def platform(make_app: AppFactory, clock: FrozenClock) -> Iterator[tuple[TestClient, FastAPI, str, RecordingMailer]]:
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
    mailer = attach_mail(app)
    try:
        yield client, app, created.totp_secret, mailer
    finally:
        client.__exit__(None, None, None)


def _teacher(client: TestClient, app: FastAPI, secret: str, clock: FrozenClock, mailer: RecordingMailer) -> None:
    request_account(client)
    assert sign_in(client, secret, clock).status_code == 302
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    assert teacher_sign_in(client).status_code == 302


def _chat(client: TestClient, app: FastAPI, message: str = "Hello") -> Any:
    token = token_of(client, "/teacher")
    return client.post(
        f"/books/{example_ids(app)[0]}/characters/1/chat?handler=Message",
        content=json.dumps({"messages": [{"role": "user", "content": message}]}).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    )


def test_a_signed_in_teacher_is_sent_from_home_to_the_teacher_page(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _teacher(client, app, secret, clock, mailer)

    home = client.get("/")
    page = client.get("/teacher")

    assert home.status_code == 302
    assert home.headers.get("location") == "/teacher"
    assert page.status_code == 200
    assert 'href="/admin"' not in page.text
    assert 'href="/settings"' not in page.text


def test_a_teacher_chat_is_billed_and_uses_the_public_model(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    models = RecordingModels()
    app.state.chat_models = models
    _teacher(client, app, secret, clock, mailer)

    answer = _chat(client, app)
    rows = cost_rows(app)
    dumped = json.dumps([[str(cell) for cell in row] for row in rows])

    assert answer.status_code == 200
    assert "Hello" in answer.text
    assert rows
    assert "Hello" not in dumped
    assert any(Decimal(str(row[10])) > 0 for row in rows)
    assert models.created_with == ["public-model"]
    assert "admin-model" not in models.created_with


def test_a_teacher_chat_is_budget_limited(platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock) -> None:
    client, app, secret, mailer = platform
    _teacher(client, app, secret, clock, mailer)
    app.state.budgets.save_limits(site_per_day=Decimal("1"), visitor_per_day=Decimal("0.000001"), messages_per_hour=60)

    first = _chat(client, app)
    second = _chat(client, app, "Again")

    assert first.status_code == 200
    assert RESTING in second.text


def test_a_teacher_chat_is_409_when_moderation_is_not_available(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _teacher(client, app, secret, clock, mailer)
    app.state.moderator = UnavailableModerator()

    answer = _chat(client, app)

    assert answer.status_code == 409


def test_a_teacher_cannot_open_a_book_that_is_not_offered(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    hidden = example_ids(app)[1]
    _teacher(client, app, secret, clock, mailer)

    assert client.get(f"/books/{hidden}").status_code == 404
    assert client.get(f"/books/{hidden}/characters/1/chat").status_code == 404


def test_a_teacher_sees_no_export_link_and_no_admin_link(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    book_id = example_ids(app)[0]
    _teacher(client, app, secret, clock, mailer)

    book = client.get(f"/books/{book_id}")
    chat = client.get(f"/books/{book_id}/characters/1/chat")
    teacher = client.get("/teacher")

    assert book.status_code == 200
    assert "/export" not in book.text
    assert 'href="/admin"' not in book.text
    assert 'href="/admin"' not in chat.text
    assert 'href="/admin"' not in teacher.text
    assert 'href="/settings"' not in teacher.text

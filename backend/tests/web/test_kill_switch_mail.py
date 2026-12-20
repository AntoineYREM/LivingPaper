"""A new kill switch alert sends the existing alert e-mail to the admin, without the message text."""

import asyncio
import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.web.csrf import HEADER_NAME
from tests.chat_fakes import ChatModels
from tests.mail_fakes import RecordingMailer
from tests.moderation_fakes import BlockingModerator
from tests.web.conftest import AppFactory
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, started, token_of
from tests.web.teacher_helpers import FailingMailer, OrderMailer, asgi_call, attach_mail, cookie_header
from tests.web.test_kill_switch import HARM, SECRET, send
from tests.web.test_visitors import PUBLIC_MODEL, example_ids, offer_examples, save_models


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def platform(make_app: AppFactory, clock: FrozenClock) -> Iterator[tuple[TestClient, FastAPI, RecordingMailer]]:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    app.state.budgets.clock = clock
    make_admin(app)
    save_models(app)
    ids = example_ids(app)
    offer_examples(app, ids[0], featured=[(ids[0], 1), (ids[0], 2), (ids[0], 3)])
    app.state.platform_offer.choose_public_model(PUBLIC_MODEL)
    app.state.chat_models = ChatModels("Hello", ", reader.")
    app.state.moderator = BlockingModerator()
    mailer = attach_mail(app)
    try:
        yield client, app, mailer
    finally:
        client.__exit__(None, None, None)


def test_a_new_alert_mails_the_admin_without_the_message(
    platform: tuple[TestClient, FastAPI, RecordingMailer],
) -> None:
    client, app, mailer = platform

    status, _body, _lines = send(client, app, HARM)

    assert status == 200
    assert len(mailer.sent) == 1
    assert "/admin/alerts" in mailer.sent[0].body
    assert HARM not in mailer.sent[0].body
    assert SECRET not in mailer.sent[0].body


def test_a_failing_mailer_does_not_break_the_chat(platform: tuple[TestClient, FastAPI, RecordingMailer]) -> None:
    client, app, _mailer = platform
    attach_mail(app, FailingMailer())

    status, body, lines = send(client, app, HARM)

    assert status == 200
    assert any(item.get("type") == "blocked" for item in lines) or "blocked" in body.lower() or "closed" in body.lower()


def test_the_alert_mail_is_sent_after_the_blocked_reply(
    platform: tuple[TestClient, FastAPI, RecordingMailer],
) -> None:
    client, app, _mailer = platform
    events: list[str] = []
    order = OrderMailer(events)
    attach_mail(app, order)
    token = token_of(client, "/")
    payload = json.dumps({"messages": [{"role": "user", "content": HARM}]}).encode()

    status, body = asyncio.run(
        asgi_call(
            app,
            "POST",
            f"/books/{example_ids(app)[0]}/characters/1/chat?handler=Message",
            [
                (b"host", b"testserver"),
                (b"content-type", b"application/json"),
                (HEADER_NAME.lower().encode(), token.encode()),
                (b"cookie", cookie_header(client)),
            ],
            payload,
            events,
        )
    )

    assert status == 200
    assert b"blocked" in body
    assert events == ["body", "mail"]
    assert len(order.sent) == 1
    assert HARM not in order.sent[0].body

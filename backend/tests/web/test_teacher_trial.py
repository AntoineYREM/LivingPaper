"""PAPER-166: a teacher tries a book for one of their classes, with the rules and the budget of that class; nothing is kept."""

import json
from decimal import Decimal
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select, table

from livingpaper.persistence.database import open_sessions
from livingpaper.web.csrf import HEADER_NAME
from tests.mail_fakes import RecordingMailer
from tests.moderation_fakes import BlockingModerator, UnavailableModerator
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import FrozenClock, token_of
from tests.web.teacher_helpers import teacher_id_of, teacher_sign_in
from tests.web.test_classes import _create
from tests.web.test_students import _class_ready, _join
from tests.web.test_students import clock as clock
from tests.web.test_students import platform as platform
from tests.web.test_visitors import example_ids

Site = tuple[TestClient, FastAPI, str, RecordingMailer]


def _say(client: TestClient, book: str, query: str, *said: str) -> Any:
    messages = [{"role": "user" if index % 2 == 0 else "assistant", "content": text} for index, text in enumerate(said)]
    return client.post(
        f"/books/{book}/characters/1/chat?handler=Message{query}",
        content=json.dumps({"messages": messages}).encode(),
        headers={HEADER_NAME: token_of(client, "/"), "Content-Type": "application/json"},
    )


def _kept(app: FastAPI) -> int:
    with open_sessions(app.state.database)() as session:
        return sum(
            int(session.execute(select(func.count()).select_from(table(name))).scalar_one())
            for name in ("conversation", "conversation_message", "kill_switch_alert")
        )


def _teacher_with_class(platform: Site, clock: FrozenClock) -> tuple[TestClient, FastAPI, str, str, str]:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    return client, app, class_id, code, book


def test_a_teacher_tries_a_book_in_the_budget_of_the_class_and_nothing_is_kept(platform: Site, clock: FrozenClock) -> None:
    client, app, class_id, _, book = _teacher_with_class(platform, clock)
    assert _create(client, "5e A", [book]).status_code == 302
    other = next(item.id for item in app.state.classes.of_teacher(teacher_id_of(app)) if item.id != class_id)
    lines = len(app.state.cost_store.lines())
    page = client.get(f"/teacher/classes/{class_id}").text
    address = f"/books/{book}/characters/1/chat?class={class_id}"
    sheet = client.get(f"/books/{book}?class={class_id}").text
    chat = client.get(address).text
    answer = _say(client, book, f"&class={class_id}", "Hello", "Yes?", "Who are you?")
    added = app.state.cost_store.lines()[lines:]

    assert f"/books/{book}?class={class_id}" in page
    assert address in sheet and f"handler=Message&class={class_id}" in chat.replace("&amp;", "&")
    assert "nothing is kept" in text_of(chat) and "4e B" in chat
    assert "Hello, reader." in "".join(json.loads(line).get("text", "") for line in answer.text.splitlines())
    assert added and {line.class_id for line in added} == {class_id} and {line.visitor_id for line in added} == {""}
    assert app.state.budgets.spent_by_class(other) == 0
    assert _kept(app) == 0


def test_a_book_for_classes_only_never_uses_the_model_of_the_public(platform: Site, clock: FrozenClock) -> None:
    client, app, _, _, book = _teacher_with_class(platform, clock)
    app.state.platform_offer.choose_public_model(app.state.platform_offer.current().class_model_id)
    sheet = client.get(f"/books/{book}")
    answer = _say(client, book, "", "Hello")

    assert sheet.status_code == 200 and "Try this book from a class" in sheet.text
    assert answer.status_code == 409
    client.cookies.clear()
    assert client.get(f"/books/{book}").status_code == 404


def test_only_the_teacher_of_the_class_tries_only_its_books(platform: Site, clock: FrozenClock) -> None:
    client, app, class_id, code, book = _teacher_with_class(platform, clock)
    third = example_ids(app)[2]
    app.state.platform_offer.offer(third, public=True, classes=True)
    unknown = _say(client, book, "&class=" + "0" * 32, "Hello").status_code
    not_in_class = client.get(f"/books/{third}?class={class_id}").status_code
    client.cookies.clear()
    visitor = client.get(f"/books/{book}?class={class_id}").status_code
    _say(client, third, f"&class={class_id}", "Hello")
    spent_by_visitor = app.state.budgets.spent_by_class(class_id)
    _join(client, code, "Julie M.")
    student = client.get(f"/books/{book}/characters/1/chat?class={class_id}").text

    assert (unknown, not_in_class, visitor) == (404, 404, 404)
    assert spent_by_visitor == 0
    assert "nothing is kept" not in text_of(student)


def test_a_try_follows_the_rules_of_the_class(platform: Site, clock: FrozenClock) -> None:
    client, app, class_id, _, book = _teacher_with_class(platform, clock)
    query = f"&class={class_id}"
    allowing = app.state.moderator
    app.state.moderator = BlockingModerator()
    blocked = _say(client, book, query, "BLOCK-ME").text
    app.state.moderator = UnavailableModerator()
    off = _say(client, book, query, "Hello").text
    off_page = client.get(f"/books/{book}/characters/1/chat?class={class_id}").text
    app.state.moderator = allowing
    app.state.classes.set_budget(class_id, Decimal(0))
    spent = _say(client, book, query, "Hello").text
    app.state.classes.set_budget(class_id, Decimal(2))
    limits = app.state.budgets.limits()
    app.state.budgets.save_limits(limits.site_per_day, limits.visitor_per_day, 1)
    limited = _say(client, book, query, "Hello").text
    clock.advance(hours=2)
    teacher_sign_in(client)
    again = _say(client, book, query, "Hello").text

    assert '"blocked"' in blocked and "reader" not in blocked and _kept(app) == 0
    assert '"calm"' in off and 'id="chat-form"' not in off_page
    assert '"calm"' in spent and "1st of next month" in spent
    assert '"calm"' in limited
    assert "reader" in again

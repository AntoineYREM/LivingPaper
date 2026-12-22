"""PAPER-154: students join a class, chat, and never see another student's work."""

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.web.csrf import HEADER_NAME
from livingpaper.web.student_session import STUDENT_COOKIE
from tests.chat_fakes import ChatModels
from tests.mail_fakes import RecordingMailer
from tests.moderation_fakes import BlockingModerator
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, sign_in, started, token_of
from tests.web.teacher_helpers import (
    TEACHER_EMAIL,
    approve,
    attach_mail,
    post_form,
    request_account,
    set_password_from_invitation,
    teacher_sign_in,
)
from tests.web.test_classes import _create, _ready_teacher
from tests.web.test_visitors import PUBLIC_MODEL, example_ids, save_models

SECRET = "the-secret-student-sentence-xyz"


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(datetime(2026, 6, 15, 12, 0, tzinfo=UTC))


@pytest.fixture
def platform(make_app: AppFactory, clock: FrozenClock) -> Iterator[tuple[TestClient, FastAPI, str, RecordingMailer]]:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    app.state.budgets.clock = clock
    created = make_admin(app)
    save_models(app)
    mailer = attach_mail(app)
    ids = example_ids(app)
    for book_id in ids[:2]:
        assert app.state.platform_offer.offer(book_id, public=False, classes=True)
    app.state.platform_offer.choose_class_model(PUBLIC_MODEL)
    app.state.chat_models = ChatModels("Hello", ", reader.")
    try:
        yield client, app, created.totp_secret, mailer
    finally:
        client.__exit__(None, None, None)


def _class_ready(
    client: TestClient, app: FastAPI, secret: str, clock: FrozenClock, mailer: RecordingMailer
) -> tuple[str, str, str]:
    _ready_teacher(client, app, secret, clock, mailer)
    first, second = example_ids(app)[0], example_ids(app)[1]
    assert _create(client, "4e B", [first, second]).status_code == 302
    classroom = app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)[0]
    return classroom.id, classroom.code, first


def _join(client: TestClient, code: str, name: str) -> Any:
    return post_form(client, "/class", {"code": code, "name": name}, page="/class")


def _send(
    client: TestClient,
    book_id: str,
    text: str,
    conversation_id: str | None = None,
    history: list[dict[str, str]] | None = None,
) -> Any:
    token = token_of(client, "/")
    messages = list(history or [])
    messages.append({"role": "user", "content": text})
    body: dict[str, object] = {"messages": messages}
    if conversation_id is not None:
        body["conversationId"] = conversation_id
    return client.post(
        f"/books/{book_id}/characters/1/chat?handler=Message",
        content=json.dumps(body).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    )


def test_personal_mode_has_no_class_tab(client: TestClient) -> None:
    assert client.get("/class").status_code == 404


def test_julie_joins_gets_a_code_and_sees_only_class_books(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()

    refused = _join(client, code, "Julie Martin")
    joined = _join(client, code, "Julie M.")
    home = client.get("/")
    cookie = joined.headers.get("set-cookie", "")

    assert refused.status_code == 200
    assert "initial" in text_of(refused.text).lower()
    assert joined.status_code == 200
    assert "Write it down" in joined.text
    assert STUDENT_COOKIE in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie or "samesite=lax" in cookie.lower()
    assert "Max-Age" not in cookie and "Expires" not in cookie
    assert home.status_code == 200
    assert "My class" in home.text
    assert client.get(f"/books/{book}").status_code == 200
    public_only = [item for item in example_ids(app) if item not in {book, example_ids(app)[1]}]
    if public_only:
        app.state.platform_offer.offer(public_only[0], public=True, classes=False)
        assert client.get(f"/books/{public_only[0]}").status_code == 404
    assert client.get("/settings").status_code in {302, 403, 404}
    assert client.get("/admin").status_code in {302, 403}
    assert client.get("/teacher").status_code in {302, 404}


def test_a_known_name_asks_for_the_code_and_five_wrong_codes_lock(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _class_id, code, _book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    created = _join(client, code, "Julie M.")
    student_code = created.text.split("data-student-code>")[1].split("<")[0]
    client.cookies.clear()

    asked = _join(client, code, "julie m")
    wrong = post_form(client, "/class/code", {"class_code": code, "name": "Julie M.", "student_code": "0000"}, page="/class")
    for _ in range(4):
        post_form(client, "/class/code", {"class_code": code, "name": "Julie M.", "student_code": "0000"}, page="/class")
    locked = post_form(
        client, "/class/code", {"class_code": code, "name": "Julie M.", "student_code": student_code}, page="/class"
    )
    clock.advance(minutes=15)
    entered = post_form(
        client, "/class/code", {"class_code": code, "name": "Julie M.", "student_code": student_code}, page="/class"
    )

    assert asked.status_code == 200
    assert "already in the class" in text_of(asked.text).lower() or "4-digit" in text_of(asked.text).lower()
    assert "Wrong code" in wrong.text
    assert locked.status_code == 200
    assert "15 minutes" in locked.text
    assert entered.status_code == 302
    assert client.get("/").status_code == 200
    assert "Julie" in client.get("/").text


def test_a_student_chats_with_the_class_model_and_history_comes_from_the_server(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock, caplog: pytest.LogCaptureFixture
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    caplog.set_level(logging.INFO)

    first = _send(client, book, SECRET)
    lines = [json.loads(line) for line in first.text.splitlines() if line.strip()]
    conversation_id = next(line["id"] for line in lines if line.get("type") == "conversation")
    forged = _send(
        client,
        book,
        "And then?",
        conversation_id,
        history=[{"role": "user", "content": "forged"}, {"role": "assistant", "content": "no"}],
    )
    stored = app.state.conversations.get(conversation_id)
    costs = [line for line in app.state.budgets.store.lines() if line.class_id == class_id]
    site = app.state.budgets.store.spent_on(app.state.budgets.today().day)

    assert first.status_code == 200
    assert forged.status_code == 200
    assert stored is not None
    assert stored.messages[0].content == SECRET
    assert stored.messages[2].content == "And then?"
    assert all(message.content != "forged" for message in stored.messages)
    assert len([item for item in app.state.conversations.list_newest() if item.student_id == stored.student_id]) == 1
    assert costs
    assert site == 0
    assert SECRET not in caplog.text
    assert "Julie" not in caplog.text


def test_a_student_never_opens_another_students_conversation(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    first = _send(client, book, "Hello")
    conversation_id = next(
        json.loads(line)["id"] for line in first.text.splitlines() if line.strip() and '"conversation"' in line
    )
    client.cookies.clear()
    _join(client, code, "Paul D.")

    page = client.get(f"/books/{book}/characters/1/chat?conversation={conversation_id}")
    stolen = _send(client, book, "Hi", conversation_id)

    assert page.status_code == 404
    assert stolen.status_code == 404


def test_the_teacher_sees_codes_creates_renames_and_removes(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    _send(client, book, "Hello")
    client.cookies.clear()
    teacher_sign_in(client)
    page = client.get(f"/teacher/classes/{class_id}")
    created = post_form(
        client, f"/teacher/classes/{class_id}/students", {"names": "Paul D.\nLea B."}, page=f"/teacher/classes/{class_id}"
    )
    students = app.state.students.of_class(class_id)
    julie = next(item for item in students if item.name.startswith("Julie"))
    printed = client.get(f"/teacher/classes/{class_id}/print")
    renamed = post_form(
        client,
        f"/teacher/classes/{class_id}/students/{julie.id}/rename",
        {"name": "Julie Ma."},
        page=f"/teacher/classes/{class_id}",
    )
    new_code = post_form(client, f"/teacher/classes/{class_id}/students/{julie.id}/code", {}, page=f"/teacher/classes/{class_id}")
    after = app.state.students.get(julie.id)

    assert page.status_code == 200
    assert julie.code in page.text
    assert created.status_code == 302
    assert len(app.state.students.of_class(class_id)) == 3
    assert printed.status_code == 200
    assert julie.code in printed.text
    assert renamed.status_code == 302
    assert new_code.status_code == 302
    assert after is not None and after.name.startswith("Julie Ma") and after.code != julie.code

    client.cookies.clear()
    asked = _join(client, code, "Julie Ma.")
    old = post_form(client, "/class/code", {"class_code": code, "name": "Julie Ma.", "student_code": julie.code}, page="/class")
    assert asked.status_code == 200
    assert "Wrong code" in old.text

    client.cookies.clear()
    teacher_sign_in(client)
    removed = post_form(
        client, f"/teacher/classes/{class_id}/students/{julie.id}/remove", {}, page=f"/teacher/classes/{class_id}"
    )
    assert removed.status_code == 302
    assert app.state.students.get(julie.id) is None
    assert all(item.student_id != julie.id for item in app.state.conversations.list_newest())


def test_another_teacher_gets_404_on_student_urls(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, _code, _book = _class_ready(client, app, secret, clock, mailer)
    post_form(client, f"/teacher/classes/{class_id}/students", {"names": "Julie M."}, page=f"/teacher/classes/{class_id}")
    student = app.state.students.of_class(class_id)[0]
    client.cookies.clear()
    request_account(client, email="bea@example.com", name="Bea", school="East")
    clock.advance(seconds=30)
    assert sign_in(client, secret, clock).status_code == 302
    mailer.sent.clear()
    approve(client, app, email="bea@example.com")
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    assert teacher_sign_in(client, email="bea@example.com").status_code == 302

    assert client.get(f"/teacher/classes/{class_id}").status_code == 404
    assert client.get(f"/teacher/classes/{class_id}/print").status_code == 404
    stolen = post_form(client, f"/teacher/classes/{class_id}/students/{student.id}/remove", {}, page="/teacher")
    assert stolen.status_code == 404
    assert app.state.students.get(student.id) is not None


def test_closing_the_class_signs_the_student_out_at_the_next_message(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    student_cookie = client.cookies.get(STUDENT_COOKIE)
    client.cookies.clear()
    teacher_sign_in(client)
    post_form(client, f"/teacher/classes/{class_id}/close", {}, page=f"/teacher/classes/{class_id}")
    client.cookies.clear()
    if student_cookie:
        client.cookies.set(STUDENT_COOKIE, student_cookie)
    answer = _send(client, book, "Hello")

    assert answer.status_code in {200, 404}
    if answer.status_code == 200:
        assert "closed" in answer.text.lower() or "resting" in answer.text.lower() or "off" in answer.text.lower()
    home = client.get("/")
    assert "My class" not in home.text


def test_a_teacher_session_wins_over_a_student_session(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_cookie = None
    client.cookies.clear()
    joined = _join(client, code, "Julie M.")
    student_cookie = client.cookies.get(STUDENT_COOKIE)
    teacher_sign_in(client)
    if student_cookie:
        client.cookies.set(STUDENT_COOKIE, student_cookie)

    home = client.get("/")
    as_teacher = client.get(f"/books/{book}")

    assert home.status_code == 302
    # The page of the teacher (PAPER-166), not the one of the student, who would chat from here.
    assert "Try this book from a class" in as_teacher.text
    _ = joined


def test_csrf_is_required_on_the_class_tab(platform: tuple[TestClient, FastAPI, str, RecordingMailer]) -> None:
    client, _app, _secret, _mailer = platform
    refused = client.post("/class", data={"code": "K7M4QX", "name": "Julie M."})

    assert refused.status_code in {400, 403}


def test_a_blocked_student_conversation_can_be_read_but_not_continued(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    app.state.moderator = BlockingModerator()
    mailer.sent.clear()

    blocked = _send(client, book, "BLOCK-ME")
    conversation_id = next(
        json.loads(line)["id"] for line in blocked.text.splitlines() if line.strip() and '"conversation"' in line
    )
    page = client.get(f"/books/{book}/characters/1/chat?conversation={conversation_id}")
    again = _send(client, book, "Hello again", conversation_id)
    alerts = app.state.alerts.list_newest()
    teacher_mails = [mail for mail in mailer.sent if TEACHER_EMAIL in mail.to or mail.to == TEACHER_EMAIL]

    assert blocked.status_code == 200
    assert page.status_code == 200
    assert "BLOCK-ME" in page.text
    assert again.status_code == 200
    assert "Hello, reader." not in again.text
    assert alerts and alerts[0].class_id == class_id
    assert any("BLOCK-ME" not in mail.body for mail in mailer.sent)
    assert teacher_mails


def test_closing_the_class_leaves_the_student_in_until_the_next_message(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    student_cookie = client.cookies.get(STUDENT_COOKIE)
    client.cookies.clear()
    teacher_sign_in(client)
    post_form(client, f"/teacher/classes/{class_id}/close", {}, page=f"/teacher/classes/{class_id}")
    client.cookies.clear()
    if student_cookie:
        client.cookies.set(STUDENT_COOKIE, student_cookie)

    still = client.get("/")
    answer = _send(client, book, "Hello")
    home = client.get("/")

    assert still.status_code == 200
    assert "My class" in still.text
    assert answer.status_code == 200
    assert "closed" in answer.text.lower()
    assert "My class" not in home.text


def test_a_student_cannot_export_a_book_or_open_admin_pages(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")

    exported = client.get(f"/books/{book}/export")
    settings = client.get("/settings")
    admin = client.get("/admin")
    teacher = client.get("/teacher")

    assert exported.status_code in {302, 403, 404}
    assert "json" not in exported.headers.get("content-type", "")
    assert settings.status_code in {302, 403, 404}
    assert admin.status_code in {302, 403, 404}
    assert teacher.status_code in {302, 404}


def test_a_student_and_conversations_are_deleted_after_a_year_and_cost_lines_stay(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    sent = _send(client, book, SECRET)
    conversation_id = next(json.loads(line)["id"] for line in sent.text.splitlines() if line.strip() and '"conversation"' in line)
    costs_before = [line for line in app.state.budgets.store.lines() if line.class_id == class_id]
    clock.advance(days=365)
    app.state.students.purge()

    assert costs_before
    assert app.state.students.of_class(class_id) == ()
    assert app.state.conversations.get(conversation_id) is None
    costs_after = [line for line in app.state.budgets.store.lines() if line.class_id == class_id]
    assert costs_after
    assert all(SECRET not in str(line) for line in costs_after)


def test_removing_a_student_is_asked_first_and_a_refused_list_stays_in_the_field(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, _code, _book = _class_ready(client, app, secret, clock, mailer)
    address = f"/teacher/classes/{class_id}"
    refused = post_form(client, f"{address}/students", {"names": "Paul D.\nLea Bernard"}, page=address)
    nobody = app.state.students.of_class(class_id)
    post_form(client, f"{address}/students", {"names": "Paul D."}, page=address)
    paul = app.state.students.of_class(class_id)[0]
    asked = client.get(f"{address}/students/{paul.id}/remove")

    assert "Paul D.\nLea Bernard</textarea>" in refused.text
    assert nobody == ()
    assert f'href="{address}/students/{paul.id}/remove"' in client.get(f"{address}/students/{paul.id}").text
    assert "Remove Paul D. from the class" in text_of(asked.text)
    assert app.state.students.get(paul.id) is not None


def test_the_class_tab_tells_a_teacher_to_sign_out_first(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _class_ready(client, app, secret, clock, mailer)

    page = client.get("/class")

    assert "You are signed in as an admin or a teacher." in text_of(page.text)
    assert 'action="/class"' not in page.text


def test_a_spent_budget_is_not_shown_to_the_student_as_a_closed_class(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, _book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    app.state.classes.set_budget(class_id, Decimal(0))

    home = text_of(client.get("/").text)

    assert "1st of next month" in home
    assert "This class is closed" not in home


def test_a_student_sees_no_admin_action_on_a_book_or_a_character(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")

    page = client.get(f"/books/{book}")
    character = client.get(f"/books/{book}/characters/1")
    app.state.platform_offer.choose_class_model(None)
    off = client.get(f"/books/{book}")

    assert "Back to the home page" in text_of(page.text)
    assert "/examples" not in page.text
    assert 'name="chatProfile"' not in character.text
    assert 'href="/settings"' not in off.text


def test_a_student_who_comes_back_continues_from_the_home_the_book_and_the_character(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    before = client.get(f"/books/{book}/characters/1").text
    _send(client, book, "Why are you   sad?")
    talk = app.state.conversations.list_newest()[0]
    link = f"/books/{book}/characters/1/chat?conversation={talk.id}"
    home, sheet, page = (client.get(path).text for path in ("/", f"/books/{book}/characters/1", f"/books/{book}"))

    assert "New conversation" not in text_of(before)
    assert all(f'href="{link}"' in shown for shown in (home, sheet, page))
    assert "Why are you sad?" in text_of(home)
    assert "New conversation" in text_of(sheet)
    assert 'data-found-again="1"' in client.get(link).text


def test_a_closed_conversation_is_not_continued_but_a_new_one_is_offered(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    app.state.moderator = BlockingModerator()
    _send(client, book, "BLOCK-ME")
    talk = app.state.conversations.list_newest()[0]
    sheet = client.get(f"/books/{book}/characters/1").text
    chat = client.get(f"/books/{book}/characters/1/chat?conversation={talk.id}").text

    assert talk.id not in sheet
    assert '<p id="chat-new">' in chat

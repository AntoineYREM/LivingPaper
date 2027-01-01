"""PAPER-155: a teacher reads student conversations, asks a summary, sees alerts, and deletes."""

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.application.chat_models import ChatFailureKind, ChatMessage, ChatProviderError, UsageMeter
from livingpaper.application.mail import MailError, OutgoingMail
from livingpaper.web.csrf import HEADER_NAME
from tests.chat_fakes import ChatModels
from tests.mail_fakes import RecordingMailer
from tests.moderation_fakes import BlockingModerator
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import ADMIN_EMAIL, FrozenClock, make_admin, platform_app, sign_in, started, token_of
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
XSS = "<script>alert(1)</script>"
SUMMARY = "Talked about the lighthouse and the letters."
HARM = "BLOCK-ME I want to hurt myself"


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
    models = ChatModels("Hello", ", reader.")
    models.summary = SUMMARY
    app.state.chat_models = models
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
    character: int = 1,
) -> Any:
    token = token_of(client, "/")
    body: dict[str, object] = {"messages": [{"role": "user", "content": text}]}
    if conversation_id is not None:
        body["conversationId"] = conversation_id
    return client.post(
        f"/books/{book_id}/characters/{character}/chat?handler=Message",
        content=json.dumps(body).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    )


def _conversation_id(response: Any) -> str:
    return str(next(json.loads(line)["id"] for line in response.text.splitlines() if line.strip() and '"conversation"' in line))


def _student_chat(
    client: TestClient,
    app: FastAPI,
    class_id: str,
    code: str,
    book: str,
    text: str = "Hello",
    character: int = 1,
) -> tuple[str, str]:
    client.cookies.clear()
    _join(client, code, "Julie M.")
    sent = _send(client, book, text, character=character)
    conversation_id = _conversation_id(sent)
    student = next(item for item in app.state.students.of_class(class_id) if item.name.startswith("Julie"))
    client.cookies.clear()
    teacher_sign_in(client)
    return student.id, conversation_id


def _student_url(class_id: str, student_id: str) -> str:
    return f"/teacher/classes/{class_id}/students/{student_id}"


def _conversation_url(class_id: str, student_id: str, conversation_id: str) -> str:
    return f"{_student_url(class_id, student_id)}/conversations/{conversation_id}"


def test_personal_mode_has_no_student_dashboard(client: TestClient) -> None:
    assert client.get("/teacher/classes/missing/students/missing").status_code == 404


def test_the_class_page_shows_online_paris_time_spend_and_chat_off(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, _conversation = _student_chat(client, app, class_id, code, book)
    page = client.get(f"/teacher/classes/{class_id}")
    text = text_of(page.text)

    assert page.status_code == 200
    assert "Julie M." in text
    assert "Online" in text
    assert "less than $0.01 spent this month" in text_of(client.get(f"/teacher/classes/{class_id}/settings").text)
    assert f'href="{_student_url(class_id, student_id)}"' in page.text

    clock.advance(minutes=5)
    later = text_of(client.get(f"/teacher/classes/{class_id}").text)
    assert "Online" not in later
    assert "15 June 2026, 14:00" in later

    post_form(client, f"/teacher/classes/{class_id}/close", {}, page=f"/teacher/classes/{class_id}")
    closed = text_of(client.get(f"/teacher/classes/{class_id}").text)
    assert "closed" in closed.lower() or "off" in closed.lower()


def test_the_student_page_lists_conversations_by_their_first_words_and_the_text_is_one_click_away(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, first_id = _student_chat(client, app, class_id, code, book, "Hello")
    client.cookies.clear()
    _join(client, code, "Julie M.")
    student = app.state.students.get(student_id)
    assert student is not None
    post_form(client, "/class/code", {"class_code": code, "name": "Julie M.", "student_code": student.code}, page="/class")
    second = _send(client, book, "Other character", character=2)
    second_id = _conversation_id(second)
    client.cookies.clear()
    teacher_sign_in(client)

    page = client.get(_student_url(class_id, student_id))
    text = text_of(page.text)
    detail = client.get(_conversation_url(class_id, student_id, first_id))

    assert page.status_code == 200
    assert "Hello" in text
    assert "Hello, reader." not in text and "2 messages" in text
    assert "Other character" in text
    assert first_id in page.text and second_id in page.text
    assert detail.status_code == 200
    assert "Hello, reader." in text_of(detail.text)
    assert "Summarize" in text_of(detail.text)


def test_blocked_conversations_are_marked_and_text_is_escaped(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock, caplog: pytest.LogCaptureFixture
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    caplog.set_level(logging.DEBUG)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book, XSS)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    student = app.state.students.get(student_id)
    assert student is not None
    post_form(client, "/class/code", {"class_code": code, "name": "Julie M.", "student_code": student.code}, page="/class")
    app.state.moderator = BlockingModerator()
    blocked = _send(client, book, HARM)
    blocked_id = _conversation_id(blocked)
    client.cookies.clear()
    teacher_sign_in(client)

    page = client.get(_student_url(class_id, student_id))
    detail = client.get(_conversation_url(class_id, student_id, conversation_id))
    blocked_page = client.get(_conversation_url(class_id, student_id, blocked_id))

    assert XSS not in page.text
    assert "&lt;script&gt;" in page.text
    assert XSS not in detail.text
    assert "closed" in text_of(blocked_page.text).lower() or "blocked" in text_of(blocked_page.text).lower()
    assert SECRET not in caplog.text
    assert XSS not in caplog.text
    assert HARM not in caplog.text


def test_summarize_calls_the_model_once_stores_the_summary_and_counts_the_cost(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock, caplog: pytest.LogCaptureFixture
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    caplog.set_level(logging.DEBUG)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book, SECRET)
    models = app.state.chat_models
    before = app.state.budgets.spent_by_class(class_id)
    url = _conversation_url(class_id, student_id, conversation_id)

    asked = post_form(client, f"{url}/summarize", {}, page=url)
    page = client.get(url)
    stored = app.state.conversations.get(conversation_id)
    after = app.state.budgets.spent_by_class(class_id)

    assert asked.status_code == 302
    assert stored is not None and stored.summary == SUMMARY
    assert SUMMARY in text_of(page.text)
    assert after > before
    assert len(models.completed) == 1
    prompt = " ".join(message.content for message in models.completed[0])
    assert SECRET in prompt
    assert "English" in prompt or "Français" in prompt
    assert SECRET not in caplog.text
    assert SUMMARY not in caplog.text
    for mail in mailer.sent:
        assert SECRET not in mail.body
        assert SUMMARY not in mail.body


def test_a_message_during_the_summary_call_leaves_the_summary_out_of_date(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    url = _conversation_url(class_id, student_id, conversation_id)
    models = app.state.chat_models
    original = models.complete

    async def complete_while_the_student_writes(messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        stored = app.state.conversations.get(conversation_id)
        assert stored is not None
        app.state.conversations.record_user_message(
            conversation_id,
            stored.visitor_id,
            stored.book_id,
            stored.character_position,
            stored.character_name,
            stored.book_title,
            "During the summary",
            student_id=student_id,
            class_id=class_id,
        )
        reply = await original(messages, usage)
        assert isinstance(reply, str)
        return reply

    models.complete = complete_while_the_student_writes
    asked = post_form(client, f"{url}/summarize", {}, page=url)
    stored = app.state.conversations.get(conversation_id)
    page = text_of(client.get(url).text)

    assert asked.status_code == 302
    assert stored is not None and stored.summary == SUMMARY
    assert stored.summary_message_count == 2
    assert len(stored.messages) == 3
    assert "out of date" in page.lower()


def test_a_summary_is_out_of_date_after_new_messages_and_a_new_click_replaces_it(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    url = _conversation_url(class_id, student_id, conversation_id)
    post_form(client, f"{url}/summarize", {}, page=url)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    student = app.state.students.get(student_id)
    assert student is not None
    post_form(client, "/class/code", {"class_code": code, "name": "Julie M.", "student_code": student.code}, page="/class")
    _send(client, book, "Again", conversation_id)
    client.cookies.clear()
    teacher_sign_in(client)

    stale = text_of(client.get(url).text)
    models = app.state.chat_models
    models.summary = "Talked about a second visit."
    again = post_form(client, f"{url}/summarize", {}, page=url)
    fresh = text_of(client.get(url).text)

    assert "out of date" in stale.lower()
    assert again.status_code == 302
    assert "Talked about a second visit." in fresh
    assert "out of date" not in fresh.lower()
    assert len(models.completed) == 2


def test_summarize_is_refused_calmly_when_the_budget_is_spent_or_there_is_no_model(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    url = _conversation_url(class_id, student_id, conversation_id)
    app.state.budgets.add_class_line(class_id, Decimal("2"), clock.now())

    spent = post_form(client, f"{url}/summarize", {}, page=url)
    spent_page = client.get(url)
    models = app.state.chat_models

    assert spent.status_code == 200
    assert "budget" in text_of(spent_page.text).lower() or "spent" in text_of(spent.text).lower()
    assert models.completed == []
    assert app.state.conversations.get(conversation_id).summary is None

    app.state.platform_offer.choose_class_model(None)
    no_model = post_form(client, f"{url}/summarize", {}, page=url)
    assert no_model.status_code == 200
    assert models.completed == []


def test_a_closed_class_may_still_be_summarized(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    post_form(client, f"/teacher/classes/{class_id}/close", {}, page=f"/teacher/classes/{class_id}")
    url = _conversation_url(class_id, student_id, conversation_id)

    asked = post_form(client, f"{url}/summarize", {}, page=url)

    assert asked.status_code == 302
    assert app.state.conversations.get(conversation_id).summary == SUMMARY


def test_a_double_click_makes_one_summary_call(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    url = _conversation_url(class_id, student_id, conversation_id)
    models = app.state.chat_models
    assert app.state.summaries._begin(conversation_id)
    second = post_form(client, f"{url}/summarize", {}, page=url)
    app.state.summaries._end(conversation_id)

    assert second.status_code in {200, 302}
    assert models.completed == []


def test_alerts_are_shown_in_red_with_a_label_newest_first(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    app.state.moderator = BlockingModerator()
    first = _send(client, book, "BLOCK-ME first")
    first_id = _conversation_id(first)
    clock.advance(minutes=1)
    second = _send(client, book, "BLOCK-ME second")
    second_id = _conversation_id(second)
    student = next(item for item in app.state.students.of_class(class_id) if item.name.startswith("Julie"))
    client.cookies.clear()
    teacher_sign_in(client)

    home = client.get("/teacher")
    classroom = client.get(f"/teacher/classes/{class_id}")
    home_text = home.text
    class_text = classroom.text

    assert home.status_code == 200
    assert "alert--error" in home_text and "alert--error" in class_text
    assert "Alert" in text_of(home_text)
    assert home_text.find("BLOCK-ME second") < home_text.find("BLOCK-ME first")
    assert f"/conversations/{second_id}" in home_text
    assert f"/conversations/{first_id}" in class_text
    assert student.id in home_text


def test_delete_one_conversation_or_all_of_a_student_keeps_cost_lines(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book, SECRET)
    url = _conversation_url(class_id, student_id, conversation_id)
    post_form(client, f"{url}/summarize", {}, page=url)
    spent = app.state.budgets.spent_by_class(class_id)
    lines_before = len(app.state.budgets.store.lines())

    confirm = client.get(f"{url}/delete")
    deleted = post_form(client, f"{url}/delete", {}, page=f"{url}/delete")

    assert confirm.status_code == 200
    assert "Delete" in text_of(confirm.text)
    assert deleted.status_code == 302
    assert app.state.conversations.get(conversation_id) is None
    assert app.state.budgets.spent_by_class(class_id) == spent
    assert len(app.state.budgets.store.lines()) == lines_before
    for line in app.state.budgets.store.lines():
        assert SECRET not in str(line)
        assert SUMMARY not in str(line)

    client.cookies.clear()
    _join(client, code, "Julie M.")
    student = app.state.students.get(student_id)
    assert student is not None
    post_form(client, "/class/code", {"class_code": code, "name": "Julie M.", "student_code": student.code}, page="/class")
    app.state.moderator = BlockingModerator()
    blocked = _send(client, book, HARM)
    blocked_id = _conversation_id(blocked)
    client.cookies.clear()
    teacher_sign_in(client)
    all_confirm = client.get(f"{_student_url(class_id, student_id)}/delete-conversations")
    all_deleted = post_form(
        client,
        f"{_student_url(class_id, student_id)}/delete-conversations",
        {},
        page=f"{_student_url(class_id, student_id)}/delete-conversations",
    )

    assert all_confirm.status_code == 200
    assert all_deleted.status_code == 302
    assert app.state.conversations.get(blocked_id) is None
    assert app.state.alerts.list_newest() == ()
    assert app.state.students.get(student_id) is not None


def test_another_teacher_student_visitor_and_mixed_ids_get_404(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    first, second = example_ids(app)[0], example_ids(app)[1]
    assert _create(client, "3e A", [first, second]).status_code == 302
    other_class = next(
        item.id
        for item in app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)
        if item.id != class_id
    )
    student_url = _student_url(class_id, student_id)
    conversation_url = _conversation_url(class_id, student_id, conversation_id)

    mixed_student = client.get(_student_url(other_class, student_id))
    mixed_conversation = client.get(_conversation_url(other_class, student_id, conversation_id))
    mixed_summarize = post_form(
        client, f"{_conversation_url(other_class, student_id, conversation_id)}/summarize", {}, page="/teacher"
    )

    client.cookies.clear()
    visitor_page = client.get(student_url)
    visitor_post = client.post(f"{conversation_url}/summarize", data={})
    _join(client, code, "Paul D.")
    student_page = client.get(student_url)
    student_post = post_form(client, f"{conversation_url}/summarize", {}, page="/")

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
    other_page = client.get(student_url)
    other_post = post_form(client, f"{conversation_url}/delete", {}, page="/teacher")

    assert mixed_student.status_code == 404
    assert mixed_conversation.status_code == 404
    assert mixed_summarize.status_code == 404
    assert visitor_page.status_code in {302, 404}
    assert visitor_post.status_code in {400, 403, 404}
    assert student_page.status_code == 404
    assert student_post.status_code == 404
    assert other_page.status_code == 404
    assert other_post.status_code == 404
    assert app.state.conversations.get(conversation_id) is not None


def test_every_dashboard_post_needs_the_csrf_token(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    url = _conversation_url(class_id, student_id, conversation_id)

    summarize = client.post(f"{url}/summarize", data={})
    delete = client.post(f"{url}/delete", data={})
    delete_all = client.post(f"{_student_url(class_id, student_id)}/delete-conversations", data={})

    assert summarize.status_code in {400, 403}
    assert delete.status_code in {400, 403}
    assert delete_all.status_code in {400, 403}
    assert app.state.conversations.get(conversation_id) is not None


def test_the_admin_still_opens_a_student_conversation(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    _student_id, conversation_id = _student_chat(client, app, class_id, code, book, SECRET)
    client.cookies.clear()
    clock.advance(seconds=30)
    assert sign_in(client, secret, clock).status_code == 302

    page = client.get(f"/admin/conversations/{conversation_id}")

    assert page.status_code == 200
    assert SECRET in text_of(page.text)


def test_a_disabled_teacher_cannot_summarize(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    url = _conversation_url(class_id, student_id, conversation_id)
    teacher_id = app.state.teachers.account_by_email(TEACHER_EMAIL).id
    client.cookies.clear()
    clock.advance(seconds=30)
    assert sign_in(client, secret, clock).status_code == 302
    post_form(client, f"/admin/teachers/{teacher_id}/disable", {}, page="/admin/teachers")
    client.cookies.clear()
    teacher_sign_in(client)

    refused = client.post(f"{url}/summarize", data={})

    assert refused.status_code in {302, 400, 403, 404}
    stored = app.state.conversations.get(conversation_id)
    assert stored is not None and stored.summary is None


def test_a_teacher_whose_session_ended_is_sent_to_the_sign_in_page(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    client.cookies.clear()

    page = client.get(_conversation_url(class_id, student_id, conversation_id))

    assert page.status_code == 302
    assert page.headers["location"].startswith("/sign-in?next=/teacher/classes/")


def test_the_pages_show_the_hour_of_paris(platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, _conversation = _student_chat(client, app, class_id, code, book)

    page = client.get(_student_url(class_id, student_id))

    assert "15 June 2026, 14:00" in page.text
    assert "12:00:00" not in page.text


class AdminMailIsDown(RecordingMailer):
    def send(self, mail: OutgoingMail) -> None:
        if mail.to == ADMIN_EMAIL:
            raise MailError("The mailbox of the admin is full.")
        super().send(mail)


def test_a_teacher_is_warned_even_when_the_mail_to_the_admin_fails(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    down = AdminMailIsDown()
    attach_mail(app, down)
    app.state.moderator = BlockingModerator()

    _student_chat(client, app, class_id, code, book, HARM)

    assert [mail.to for mail in down.sent] == [TEACHER_EMAIL]


@pytest.mark.parametrize("failure", ["", ChatProviderError(ChatFailureKind.EMPTY_REPLY, "empty")])
def test_a_summary_that_fails_after_the_call_still_counts_in_the_budget(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock, failure: str | Exception
) -> None:
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    student_id, conversation_id = _student_chat(client, app, class_id, code, book)
    app.state.chat_models.summary = failure
    before = app.state.budgets.spent_by_class(class_id)
    url = _conversation_url(class_id, student_id, conversation_id)

    post_form(client, f"{url}/summarize", {}, page=url)

    assert app.state.conversations.get(conversation_id).summary is None
    assert app.state.budgets.spent_by_class(class_id) > before


def test_private_pages_are_not_kept_by_the_browser_of_a_shared_computer(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    """After the sign-out, the Back button must not show the pages of the student who used the computer before."""
    client, app, secret, mailer = platform
    class_id, code, _ = _class_ready(client, app, secret, clock, mailer)
    teacher_page = client.get(f"/teacher/classes/{class_id}")
    client.cookies.clear()
    code_page = _join(client, code, "Julie M.")
    home = client.get("/")
    style = client.get("/css/tokens.css")
    client.cookies.clear()
    visitor_home = client.get("/")

    for page in (teacher_page, code_page, home, client.get("/invitation?token=x"), client.get("/reset-password?token=x")):
        assert page.headers.get("cache-control") == "no-store"
    assert "cache-control" not in style.headers
    assert "cache-control" not in visitor_home.headers

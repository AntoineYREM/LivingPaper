"""PAPER-162: a teacher deletes a class, the admin deletes the account of a teacher; only the costs are left."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy import table as table_of

from livingpaper.persistence.database import open_sessions
from tests.mail_fakes import RecordingMailer
from tests.moderation_fakes import BlockingModerator
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import FrozenClock, sign_in
from tests.web.teacher_helpers import post_form, teacher_id_of, teacher_sign_in
from tests.web.test_students import _class_ready, _join, _send
from tests.web.test_students import clock as clock
from tests.web.test_students import platform as platform

Site = tuple[TestClient, FastAPI, str, RecordingMailer]
TABLES = (
    "classroom",
    "classroom_book",
    "student",
    "student_session",
    "conversation",
    "conversation_message",
    "kill_switch_alert",
)


def _rows(app: FastAPI, *tables: str) -> dict[str, int]:
    with open_sessions(app.state.database)() as session:
        return {table: int(session.execute(select(func.count()).select_from(table_of(table))).scalar_one()) for table in tables}


@pytest.fixture
def busy_class(platform: Site, clock: FrozenClock) -> Iterator[tuple[Site, str]]:
    """A class with a student, a conversation, and one the kill switch closed."""
    client, app, secret, mailer = platform
    class_id, code, book = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    _join(client, code, "Julie M.")
    _send(client, book, "Hello")
    app.state.moderator = BlockingModerator()
    _send(client, book, "BLOCK-ME")
    client.cookies.clear()
    yield platform, class_id


def test_deleting_a_class_is_asked_first_and_leaves_only_the_costs(busy_class: tuple[Site, str]) -> None:
    (client, app, _, _), class_id = busy_class
    teacher_sign_in(client)
    address = f"/teacher/classes/{class_id}/delete"
    before = _rows(app, *TABLES, "cost_line")
    asked = client.get(address)
    kept = _rows(app, *TABLES, "cost_line")
    deleted = post_form(client, address, {})
    after = _rows(app, *TABLES, "cost_line")

    assert all(before.values()) and kept == before
    assert "all their conversations" in text_of(asked.text)
    assert deleted.headers["location"] == "/teacher"
    assert after == {**dict.fromkeys(TABLES, 0), "cost_line": before["cost_line"]}
    assert client.get(f"/teacher/classes/{class_id}").status_code == 404


def test_nobody_else_deletes_a_class_or_an_account(busy_class: tuple[Site, str], clock: FrozenClock) -> None:
    (client, app, secret, _), class_id = busy_class
    teacher = teacher_id_of(app)
    as_visitor = [post_form(client, path, {}, page="/") for path in (f"/teacher/classes/{class_id}/delete",)]
    by_visitor = post_form(client, f"/admin/teachers/{teacher}/delete", {}, page="/")
    teacher_sign_in(client)
    by_teacher = post_form(client, f"/admin/teachers/{teacher}/delete", {}, page="/teacher")
    client.cookies.clear()
    sign_in(client, secret, clock)
    by_admin = post_form(client, f"/teacher/classes/{class_id}/delete", {}, page="/admin")

    assert {answer.status_code for answer in (*as_visitor, by_visitor, by_teacher, by_admin)} <= {302, 403, 404}
    assert app.state.classes.store.get(class_id) is not None
    assert app.state.teachers.get_account(teacher) is not None


def test_deleting_the_account_of_a_teacher_takes_the_classes_away(busy_class: tuple[Site, str], clock: FrozenClock) -> None:
    (client, app, secret, _), _class_id = busy_class
    teacher = teacher_id_of(app)
    clock.advance(minutes=1)
    sign_in(client, secret, clock)
    address = f"/admin/teachers/{teacher}/delete"
    asked = client.get(address)
    deleted = post_form(client, address, {})
    after = _rows(app, *TABLES, "teacher_account", "teacher_session")
    client.cookies.clear()

    assert "its 1 class" in text_of(asked.text)
    assert deleted.status_code == 302
    assert not any(after.values())
    assert teacher_sign_in(client).status_code == 200
    assert post_form(client, address, {}, page="/").status_code in {302, 403, 404}

"""PAPER-153: a teacher creates classes, the limits, the budgets, and the security rules."""

import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.web.csrf import FIELD_NAME
from tests.mail_fakes import RecordingMailer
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
from tests.web.test_visitors import example_ids, save_models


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
    app.state.platform_offer.choose_class_model("b" * 32)
    try:
        yield client, app, created.totp_secret, mailer
    finally:
        client.__exit__(None, None, None)


def _admin(client: TestClient, secret: str, clock: FrozenClock) -> None:
    clock.advance(seconds=30)
    assert sign_in(client, secret, clock).status_code == 302


def _ready_teacher(client: TestClient, app: FastAPI, secret: str, clock: FrozenClock, mailer: RecordingMailer) -> None:
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    assert teacher_sign_in(client).status_code == 302


def _books(app: FastAPI) -> tuple[str, str]:
    ids = example_ids(app)
    return ids[0], ids[1]


def _create(
    client: TestClient,
    name: str,
    books: list[str],
    informed: bool = True,
) -> Any:
    data: dict[str, str] = {"name": name}
    if informed:
        data["informed"] = "1"
    token = token_of(client, "/teacher")
    payload: dict[str, str | list[str]] = {FIELD_NAME: token, **data, "book": books}
    return client.post("/teacher/classes", data=payload)


def test_personal_mode_has_no_class_or_privacy_page(client: TestClient) -> None:
    assert client.get("/privacy").status_code == 404
    assert client.get("/teacher/classes/missing").status_code == 404


def test_a_teacher_creates_a_class_with_two_books_and_gets_its_code(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, second = _books(app)

    created = _create(client, "4e B", [first, second])
    home = client.get("/teacher")
    stored = app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)

    assert created.status_code == 302
    assert home.status_code == 200
    assert "4e B" in text_of(home.text)
    assert len(stored) == 1
    assert stored[0].code in home.text
    assert set(stored[0].book_ids) == {first, second}
    page = client.get(f"/teacher/classes/{stored[0].id}")
    assert page.status_code == 200
    assert stored[0].code in page.text
    assert 'href="/privacy"' in client.get("/teacher").text


def test_the_informed_checkbox_is_required(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, second = _books(app)

    refused = _create(client, "4e B", [first, second], informed=False)
    home = client.get("/teacher")

    assert refused.status_code == 200
    assert app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id) == ()
    assert "informed" in text_of(home.text).lower() or "students" in text_of(refused.text).lower()


def test_an_eleventh_class_is_refused(platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, _second = _books(app)
    for index in range(10):
        assert _create(client, f"Class {index}", [first]).status_code == 302

    refused = _create(client, "Class 10", [first])
    teacher_id = app.state.teachers.account_by_email(TEACHER_EMAIL).id

    assert refused.status_code == 200
    assert len(app.state.classes.of_teacher(teacher_id)) == 10


def test_the_teacher_can_edit_close_reopen_and_ask_a_new_code(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, second = _books(app)
    _create(client, "4e B", [first, second])
    classroom = app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)[0]
    old = classroom.code

    edited = post_form(
        client,
        f"/teacher/classes/{classroom.id}",
        {"name": "4e C", "book": first},
        page=f"/teacher/classes/{classroom.id}",
    )
    closed = post_form(client, f"/teacher/classes/{classroom.id}/close", {}, page=f"/teacher/classes/{classroom.id}")
    after_close = app.state.classes.owned(classroom.teacher_id, classroom.id)
    reopened = post_form(client, f"/teacher/classes/{classroom.id}/reopen", {}, page=f"/teacher/classes/{classroom.id}")
    renewed = post_form(client, f"/teacher/classes/{classroom.id}/code", {}, page=f"/teacher/classes/{classroom.id}")
    after = app.state.classes.owned(classroom.teacher_id, classroom.id)

    assert edited.status_code == 302
    assert closed.status_code == 302
    assert after_close is not None and after_close.closed and after_close.name == "4e C"
    assert after_close.book_ids == (first,)
    assert reopened.status_code == 302
    assert renewed.status_code == 302
    assert after is not None and not after.closed and after.code != old


def test_a_teacher_never_sees_or_changes_another_teachers_class(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, _second = _books(app)
    _create(client, "4e B", [first])
    classroom = app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)[0]
    client.cookies.clear()
    request_account(client, email="bea@example.com", name="Bea", school="East")
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app, email="bea@example.com")
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    assert teacher_sign_in(client, email="bea@example.com").status_code == 302

    seen = client.get(f"/teacher/classes/{classroom.id}")
    stolen = post_form(
        client,
        f"/teacher/classes/{classroom.id}",
        {"name": "Stolen", "book": first},
        page="/teacher",
    )
    closed = post_form(client, f"/teacher/classes/{classroom.id}/close", {}, page="/teacher")
    code = post_form(client, f"/teacher/classes/{classroom.id}/code", {}, page="/teacher")

    assert seen.status_code == 404
    assert stolen.status_code == 404
    assert closed.status_code == 404
    assert code.status_code == 404
    kept = app.state.classes.owned(classroom.teacher_id, classroom.id)
    assert kept is not None and kept.name == "4e B" and not kept.closed


def test_a_visitor_and_the_admin_cannot_create_or_change_classes(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, _second = _books(app)
    _create(client, "4e B", [first])
    classroom = app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)[0]
    client.cookies.clear()

    visitor = _create(client, "Hack", [first])
    visitor_close = client.post(f"/teacher/classes/{classroom.id}/close", data={FIELD_NAME: token_of(client, "/")})
    _admin(client, secret, clock)
    admin_create = _create(client, "Admin class", [first])
    admin_close = post_form(client, f"/teacher/classes/{classroom.id}/close", {}, page="/admin")

    teacher_id = app.state.teachers.account_by_email(TEACHER_EMAIL).id
    assert visitor.status_code in {302, 403, 404}
    assert visitor_close.status_code in {302, 403, 404}
    assert admin_create.status_code in {302, 403, 404}
    assert admin_close.status_code in {302, 403, 404}
    assert len(app.state.classes.of_teacher(teacher_id)) == 1
    kept = app.state.classes.owned(teacher_id, classroom.id)
    assert kept is not None and not kept.closed


def test_a_forged_book_is_refused_and_a_withdrawn_book_is_no_longer_usable(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, second = _books(app)
    forged = _create(client, "4e B", [first, "not-offered"])
    _create(client, "4e B", [first, second])
    classroom = app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)[0]
    app.state.platform_offer.offer(second, public=False, classes=False)

    usable = app.state.classes.usable_books(classroom.id)
    edit = post_form(
        client,
        f"/teacher/classes/{classroom.id}",
        {"name": "4e B", "book": second},
        page=f"/teacher/classes/{classroom.id}",
    )

    assert forged.status_code == 200
    assert usable == (first,)
    assert edit.status_code == 200


def test_every_class_post_needs_the_csrf_token(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, _second = _books(app)
    missing = client.post("/teacher/classes", data={"name": "4e B", "informed": "1", "book": first})
    _create(client, "4e B", [first])
    classroom = app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)[0]
    close = client.post(f"/teacher/classes/{classroom.id}/close", data={})

    assert missing.status_code in {400, 403}
    assert close.status_code in {400, 403}


def test_two_simultaneous_posts_cannot_pass_the_ten_class_limit(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, _second = _books(app)
    for index in range(9):
        assert _create(client, f"Class {index}", [first]).status_code == 302
    token = token_of(client, "/teacher")
    cookies = dict(client.cookies)
    results: list[int] = []

    def post(name: str) -> None:
        other = TestClient(app, follow_redirects=False)
        try:
            other.cookies.update(cookies)
            answer = other.post(
                "/teacher/classes",
                data={FIELD_NAME: token, "name": name, "informed": "1", "book": first},
            )
            results.append(answer.status_code)
        finally:
            other.close()

    workers = [threading.Thread(target=post, args=(f"Race {index}",)) for index in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    teacher_id = app.state.teachers.account_by_email(TEACHER_EMAIL).id
    assert len(app.state.classes.of_teacher(teacher_id)) == 10
    assert results.count(302) == 1


def test_the_class_cap_and_the_all_classes_cap_turn_the_chat_off_until_the_first(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, second = _books(app)
    _create(client, "4e B", [first])
    _create(client, "3e A", [second])
    teacher_id = app.state.teachers.account_by_email(TEACHER_EMAIL).id
    classes = app.state.classes.of_teacher(teacher_id)
    one, two = classes[0], classes[1]
    app.state.budgets.add_class_line(one.id, Decimal("2"), clock.now())

    home = client.get("/teacher")
    state_one = app.state.class_chat.state(one.id)
    state_two = app.state.class_chat.state(two.id)

    assert state_one.on is False and state_one.reason == "class_budget"
    assert state_two.on is True
    assert "resting" in text_of(home.text).lower() or "1st" in text_of(home.text).lower() or "month" in text_of(home.text).lower()

    app.state.budgets.add_class_line(two.id, Decimal("18"), clock.now())
    all_home = client.get("/teacher")
    assert app.state.class_chat.state(two.id).reason == "all_classes_budget"
    assert "classes" in text_of(all_home.text).lower()

    clock.set(datetime(2026, 7, 1, 10, 0, tzinfo=UTC))
    app.state.budgets.clock = clock
    assert app.state.class_chat.state(one.id).on is True
    assert app.state.class_chat.state(two.id).on is True


def test_class_costs_stay_out_of_the_visitor_spending_and_visitor_costs_out_of_a_class(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, _second = _books(app)
    _create(client, "4e B", [first])
    classroom = app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)[0]
    app.state.budgets.add_class_line(classroom.id, Decimal("1.25"), clock.now())
    from livingpaper.domain.costs import CostLine

    app.state.budgets.add_line(
        CostLine(
            at=clock.now(),
            day="2026-06-15",
            visitor_id="visitor",
            ip_hash="a" * 64,
            kind="reply",
            model_id="m",
            input_tokens=1,
            cached_input_tokens=0,
            output_tokens=1,
            cost=Decimal("0.40"),
        )
    )
    _admin(client, secret, clock)
    spending = client.get("/admin/spending")
    budgets = client.get("/admin/budgets")

    assert app.state.budgets.today().cost == Decimal("0.40")
    assert app.state.budgets.spent_by_class(classroom.id) == Decimal("1.25")
    assert "1.25" in spending.text
    assert "4e B" in spending.text
    assert 'name="classBudget"' in budgets.text or 'id="class-budget"' in budgets.text


def test_the_admin_edits_the_class_amounts_and_limits(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, _mailer = platform
    _admin(client, secret, clock)
    saved = post_form(
        client,
        "/admin/budgets?handler=ClassLimits",
        {
            "classBudget": "3",
            "allClasses": "25",
            "classesPerTeacher": "8",
            "studentsPerClass": "30",
        },
        page="/admin/budgets",
    )
    limits = app.state.budgets.class_limits()

    assert saved.status_code == 302
    assert limits.class_per_month == Decimal("3")
    assert limits.all_classes_per_month == Decimal("25")
    assert limits.classes_per_teacher == 8
    assert limits.students_per_class == 30


def test_the_privacy_page_states_the_facts_of_the_specification(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer],
) -> None:
    client, _app, _secret, _mailer = platform
    page = client.get("/privacy")
    text = text_of(page.text).lower()

    assert page.status_code == 200
    assert "1 year" in text or "one year" in text
    assert "30 days" in text
    assert "admin" in text
    assert "openai" in text
    assert "first name" in text
    assert "backup" not in text
    assert 'href="/privacy"' in client.get("/").text


def test_a_disabled_teachers_classes_are_off(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    first, _second = _books(app)
    _create(client, "4e B", [first])
    classroom = app.state.classes.of_teacher(app.state.teachers.account_by_email(TEACHER_EMAIL).id)[0]
    client.cookies.clear()
    _admin(client, secret, clock)
    post_form(client, f"/admin/teachers/{classroom.teacher_id}/disable", {}, page="/admin/teachers")

    state = app.state.class_chat.state(classroom.id)

    assert state.on is False
    assert state.reason == "teacher_disabled"


def test_creating_a_class_opens_it_and_what_changes_it_is_on_its_settings_page(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    _ready_teacher(client, app, secret, clock, mailer)
    created = _create(client, "4e B", [])
    classroom = app.state.classes.list_all()[0]
    address = f"/teacher/classes/{classroom.id}"
    page = client.get(address).text
    settings = client.get(f"{address}/settings").text
    refused = post_form(client, address, {"name": " "}, page=address)
    client.cookies.clear()

    assert created.headers["location"] == address
    assert classroom.code in page and 'id="class-name"' not in page and "/close" not in page
    assert 'id="class-name"' in settings and "/close" in settings and f"{address}/code" in settings
    assert refused.status_code == 200 and "Class settings" in text_of(refused.text)
    assert client.get(f"{address}/settings").status_code == 302

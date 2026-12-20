"""PAPER-152: teacher requests, approval, invitation, sign-in, reset, disable, and the security rules."""

import asyncio
import logging
from collections.abc import Iterator
from urllib.parse import urlencode

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.web.csrf import FIELD_NAME
from tests.mail_fakes import RecordingMailer
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import (
    ADMIN_EMAIL,
    FrozenClock,
    make_admin,
    platform_app,
    sign_in,
    started,
    token_of,
)
from tests.web.teacher_helpers import (
    TEACHER_COOKIE,
    TEACHER_EMAIL,
    TEACHER_NAME,
    TEACHER_PASSWORD,
    TEACHER_SCHOOL,
    FailingMailer,
    OrderMailer,
    approve,
    asgi_call,
    attach_mail,
    cookie_header,
    post_form,
    request_account,
    set_password_from_invitation,
    teacher_id_of,
    teacher_sign_in,
    token_from_mail,
)
from tests.web.test_budgets import FakeTurnstile

RECEIVED = "Your request was received"


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def platform(make_app: AppFactory, clock: FrozenClock) -> Iterator[tuple[TestClient, FastAPI, str, RecordingMailer]]:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    created = make_admin(app)
    mailer = attach_mail(app)
    try:
        yield client, app, created.totp_secret, mailer
    finally:
        client.__exit__(None, None, None)


def _admin(client: TestClient, secret: str, clock: FrozenClock) -> None:
    assert sign_in(client, secret, clock).status_code == 302


def test_personal_mode_has_none_of_the_teacher_routes(client: TestClient) -> None:
    for path in (
        "/teacher-request",
        "/teacher/sign-in",
        "/teacher/forgot-password",
        "/invitation",
        "/reset-password",
        "/teacher",
        "/admin/teacher-requests",
        "/admin/teachers",
    ):
        assert client.get(path).status_code == 404
    home = client.get("/").text
    assert 'href="/teacher-request"' not in home
    assert "I am a teacher" not in text_of(home)


def test_platform_home_and_sign_in_link_to_the_teacher_form(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer],
) -> None:
    client, _app, _secret, _mailer = platform
    home = client.get("/").text
    sign_in_page = client.get("/sign-in").text

    assert 'href="/teacher-request"' in home
    assert 'href="/teacher-request"' in sign_in_page
    assert "I am a teacher" in text_of(home)


def test_a_request_is_kept_and_the_admin_is_mailed(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer],
) -> None:
    client, app, _secret, mailer = platform

    answer = request_account(client)

    assert answer.status_code == 200
    assert RECEIVED in text_of(answer.text)
    assert app.state.teachers.request_by_email(TEACHER_EMAIL) is not None
    assert len(mailer.sent) == 1
    assert mailer.sent[0].to == ADMIN_EMAIL
    assert "/admin/teacher-requests" in mailer.sent[0].body
    assert TEACHER_NAME in mailer.sent[0].body


def test_the_admin_email_gets_the_same_answer_and_creates_nothing(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer],
) -> None:
    client, app, _secret, mailer = platform
    ordinary = request_account(client, email="other@example.com")
    mailer.sent.clear()

    admin_try = request_account(client, email=ADMIN_EMAIL, name="Owner")

    assert admin_try.status_code == ordinary.status_code
    assert text_of(admin_try.text) == text_of(ordinary.text)
    assert app.state.teachers.request_by_email(ADMIN_EMAIL) is None
    assert mailer.sent == []
    assert ADMIN_EMAIL not in text_of(admin_try.text) or RECEIVED in text_of(admin_try.text)


def test_a_duplicate_request_or_account_reveals_nothing(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    first = request_account(client)
    mailer.sent.clear()
    second = request_account(client)
    _admin(client, secret, clock)
    approve(client, app)
    client.cookies.clear()
    third = request_account(client)

    assert text_of(first.text) == text_of(second.text) == text_of(third.text)
    assert len(app.state.teachers.list_requests()) == 0
    assert mailer.sent == [] or all(mail.to != ADMIN_EMAIL or "Ada" not in mail.body for mail in mailer.sent)


def test_header_injection_and_bad_lengths_are_refused(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer],
) -> None:
    client, app, _secret, mailer = platform

    injected = request_account(client, name="Ada\nBcc: spy@example.com")
    too_long = request_account(client, school="S" * 201)
    bad_email = request_account(client, email="not-an-email")

    assert injected.status_code == 200
    assert RECEIVED not in text_of(injected.text)
    assert RECEIVED not in text_of(too_long.text)
    assert RECEIVED not in text_of(bad_email.text)
    assert app.state.teachers.list_requests() == ()
    assert mailer.sent == []


def test_the_request_form_needs_csrf(platform: tuple[TestClient, FastAPI, str, RecordingMailer]) -> None:
    client, app, _secret, _mailer = platform
    client.get("/teacher-request")

    answer = client.post("/teacher-request", data={"name": TEACHER_NAME, "email": TEACHER_EMAIL, "school": TEACHER_SCHOOL})

    assert answer.status_code == 400
    assert app.state.teachers.list_requests() == ()


def test_the_request_form_is_rate_limited_per_ip(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer],
) -> None:
    client, _app, _secret, _mailer = platform
    for index in range(5):
        request_account(client, email=f"teacher{index}@example.com")

    blocked = request_account(client, email="later@example.com")

    assert "15" in text_of(blocked.text) or "wait" in text_of(blocked.text).lower()
    assert RECEIVED not in text_of(blocked.text)


def test_turnstile_is_checked_on_the_request_form_when_configured(make_app: AppFactory, clock: FrozenClock) -> None:
    app = platform_app(make_app, turnstile_site_key="site", turnstile_secret_key="secret")
    client = started(app)
    app.state.clock = clock
    make_admin(app)
    attach_mail(app)
    app.state.turnstile = FakeTurnstile(accept=True)
    try:
        page = client.get("/teacher-request")
        refused = request_account(client)
        accepted = request_account(client, extra={"cf-turnstile-response": "ok-token"})
    finally:
        client.__exit__(None, None, None)

    assert "cf-turnstile" in page.text
    assert RECEIVED not in text_of(refused.text)
    assert RECEIVED in text_of(accepted.text)


def test_a_failing_mailer_does_not_break_the_request_form(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer],
) -> None:
    client, app, _secret, _mailer = platform
    attach_mail(app, FailingMailer())

    answer = request_account(client)

    assert answer.status_code == 200
    assert RECEIVED in text_of(answer.text)
    assert app.state.teachers.request_by_email(TEACHER_EMAIL) is not None


def test_approve_creates_the_account_and_refuse_deletes_the_request(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    request_account(client, email="bea@example.com", name="Bea")
    _admin(client, secret, clock)
    listing = client.get("/admin/teacher-requests")
    mailer.sent.clear()

    approved = approve(client, app)
    refused = post_form(
        client,
        f"/admin/teacher-requests/{app.state.teachers.request_by_email('bea@example.com').id}/refuse",
        {},
        page="/admin/teacher-requests",
    )

    assert listing.status_code == 200
    assert TEACHER_EMAIL in listing.text
    assert approved.status_code in {200, 302}
    assert refused.status_code in {200, 302}
    assert app.state.teachers.account_by_email(TEACHER_EMAIL) is not None
    assert app.state.teachers.request_by_email("bea@example.com") is None
    assert app.state.teachers.account_by_email("bea@example.com") is None
    assert any("invitation" in mail.body.lower() or "password" in mail.body.lower() for mail in mailer.sent)
    assert all(mail.to != "bea@example.com" for mail in mailer.sent)


def test_an_approval_says_when_the_email_could_not_be_sent(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, _mailer = platform
    request_account(client)
    attach_mail(app, FailingMailer())
    _admin(client, secret, clock)

    answer = approve(client, app)
    page = client.get("/admin/teacher-requests") if answer.status_code == 302 else answer
    if answer.status_code == 302:
        page = client.get(answer.headers["location"])

    assert app.state.teachers.account_by_email(TEACHER_EMAIL) is not None
    assert "could not be sent" in text_of(page.text).lower() or "e-mail" in text_of(page.text).lower()


def test_the_invitation_get_does_not_consume_the_token_and_post_sets_the_password(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    token = token_from_mail(mailer.sent[-1].body)
    client.cookies.clear()

    first = client.get(f"/invitation?token={token}")
    second = client.get(f"/invitation?token={token}")
    posted = set_password_from_invitation(client, mailer)
    used = client.get(f"/invitation?token={token}")

    assert first.status_code == 200
    assert second.status_code == 200
    assert 'name="password"' in first.text
    assert posted.status_code in {200, 302}
    assert "already" in text_of(used.text).lower() or "used" in text_of(used.text).lower()
    signed = teacher_sign_in(client)
    assert signed.status_code == 302
    home = client.get("/teacher")
    assert home.status_code == 200
    assert TEACHER_NAME in home.text
    assert "classes will appear here" in text_of(home.text).lower()


def test_an_expired_invitation_says_so(platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    token = token_from_mail(mailer.sent[-1].body)
    clock.advance(days=7, seconds=1)
    client.cookies.clear()

    page = client.get(f"/invitation?token={token}")

    assert "expired" in text_of(page.text).lower()


def test_teacher_sign_in_failures_look_the_same(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()

    unknown = teacher_sign_in(client, email="nobody@example.com")
    wrong = teacher_sign_in(client, password="wrong-password-1")
    clock.advance(seconds=30)
    _admin(client, secret, clock)
    post_form(client, f"/admin/teachers/{teacher_id_of(app)}/disable", {}, page="/admin/teachers")
    client.cookies.clear()
    disabled = teacher_sign_in(client)

    assert unknown.status_code == wrong.status_code == disabled.status_code == 200
    assert text_of(unknown.text) == text_of(wrong.text) == text_of(disabled.text)


def test_the_teacher_session_cookie_is_http_only_lax_and_lasts_thirty_days(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    answer = teacher_sign_in(client)
    header = answer.headers["set-cookie"].lower()

    assert TEACHER_COOKIE in answer.cookies
    assert "httponly" in header
    assert "samesite=lax" in header
    assert "max-age=2592000" in header
    clock.advance(days=30, seconds=1)
    assert client.get("/teacher").status_code in {302, 404}


def test_the_teacher_session_cookie_is_secure_on_https(make_app: AppFactory, clock: FrozenClock) -> None:
    app = platform_app(make_app)
    client = TestClient(app, follow_redirects=False, base_url="https://testserver")
    with client:
        app.state.clock = clock
        created = make_admin(app)
        mailer = attach_mail(app)
        request_account(client)
        sign_in(client, created.totp_secret, clock)
        mailer.sent.clear()
        approve(client, app)
        client.cookies.clear()
        set_password_from_invitation(client, mailer)
        client.cookies.clear()
        answer = teacher_sign_in(client)

    assert "secure" in answer.headers["set-cookie"].lower()


def test_five_wrong_teacher_attempts_wait_fifteen_minutes(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    for _ in range(5):
        teacher_sign_in(client, password="wrong-password-1")

    blocked = teacher_sign_in(client)
    assert blocked.status_code == 200
    assert "15" in text_of(blocked.text) or "wait" in text_of(blocked.text).lower()
    clock.advance(minutes=15, seconds=1)
    assert teacher_sign_in(client).status_code == 302


def test_a_teacher_session_cannot_open_admin_pages_and_an_admin_session_is_not_a_teacher(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    admin_teacher_home = client.get("/teacher")
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    teacher_sign_in(client)

    settings = client.get("/settings")
    admin = client.get("/admin")
    requests_page = client.get("/admin/teacher-requests")
    token = token_of(client, "/teacher")
    disable = client.post(f"/admin/teachers/{teacher_id_of(app)}/disable", data={FIELD_NAME: token})

    assert admin_teacher_home.status_code in {302, 403, 404}
    assert settings.status_code in {302, 403}
    assert admin.status_code in {302, 403}
    assert requests_page.status_code in {302, 403}
    assert disable.status_code in {302, 403}
    if settings.status_code == 302:
        assert "/sign-in" in settings.headers.get("location", "")


def test_forgotten_password_answers_the_same_whether_the_email_exists(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    mailer.sent.clear()

    known = post_form(client, "/teacher/forgot-password", {"email": TEACHER_EMAIL})
    unknown = post_form(client, "/teacher/forgot-password", {"email": "nobody@example.com"})
    admin_try = post_form(client, "/teacher/forgot-password", {"email": ADMIN_EMAIL})

    assert text_of(known.text) == text_of(unknown.text) == text_of(admin_try.text)
    assert any(mail.to == TEACHER_EMAIL for mail in mailer.sent)
    assert all(mail.to != "nobody@example.com" and mail.to != ADMIN_EMAIL for mail in mailer.sent)


def test_a_reset_link_lasts_one_hour_and_ends_other_sessions(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    teacher_sign_in(client)
    old_cookie = client.cookies.get(TEACHER_COOKIE)
    post_form(client, "/teacher/forgot-password", {"email": TEACHER_EMAIL})
    token = token_from_mail(mailer.sent[-1].body)
    opened = client.get(f"/reset-password?token={token}")
    posted = post_form(
        client,
        f"/reset-password?token={token}",
        {"password": "a-new-teacher-pass", "password_confirm": "a-new-teacher-pass"},
        page=f"/reset-password?token={token}",
    )
    client.cookies.clear()
    if old_cookie:
        client.cookies.set(TEACHER_COOKIE, old_cookie)
    stale = client.get("/teacher")
    client.cookies.clear()
    fresh = teacher_sign_in(client, password="a-new-teacher-pass")

    assert opened.status_code == 200
    assert posted.status_code in {200, 302}
    assert stale.status_code in {302, 404}
    assert fresh.status_code == 302

    clock.advance(hours=1, seconds=1)
    post_form(client, "/teacher/forgot-password", {"email": TEACHER_EMAIL})
    expired_token = token_from_mail(mailer.sent[-1].body)
    clock.advance(hours=1, seconds=1)
    expired = client.get(f"/reset-password?token={expired_token}")
    assert "expired" in text_of(expired.text).lower()


def test_disable_ends_sessions_at_once_and_enable_restores(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    teacher_sign_in(client)
    teacher_cookie = client.cookies.get(TEACHER_COOKIE)
    client.cookies.clear()
    clock.advance(seconds=30)
    _admin(client, secret, clock)
    post_form(client, f"/admin/teachers/{teacher_id_of(app)}/disable", {}, page="/admin/teachers")
    client.cookies.clear()
    if teacher_cookie:
        client.cookies.set(TEACHER_COOKIE, teacher_cookie)
    blocked = client.get("/teacher")
    client.cookies.clear()
    refused_reset = post_form(client, "/teacher/forgot-password", {"email": TEACHER_EMAIL})
    clock.advance(seconds=30)
    _admin(client, secret, clock)
    post_form(client, f"/admin/teachers/{teacher_id_of(app)}/enable", {}, page="/admin/teachers")
    client.cookies.clear()
    restored = teacher_sign_in(client)

    assert blocked.status_code in {302, 404}
    assert refused_reset.status_code == 200
    assert restored.status_code == 302


def test_logs_never_hold_a_password_a_token_a_link_or_an_email(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock, caplog: pytest.LogCaptureFixture
) -> None:
    client, app, secret, mailer = platform
    caplog.set_level(logging.DEBUG, logger="livingpaper")
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    token = token_from_mail(mailer.sent[-1].body)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    teacher_sign_in(client, password="wrong-password-1")

    assert TEACHER_PASSWORD not in caplog.text
    assert token not in caplog.text
    assert TEACHER_EMAIL not in caplog.text
    assert ADMIN_EMAIL not in caplog.text
    assert "invitation?token=" not in caplog.text


def test_teacher_sign_out_ends_the_session(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    teacher_sign_in(client)
    post_form(client, "/teacher/sign-out", {}, page="/teacher")

    assert client.get("/teacher").status_code in {302, 404}


def test_links_in_teacher_emails_use_the_public_address_only(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)

    assert "https://books.example/invitation?token=" in mailer.sent[-1].body
    assert "testserver" not in mailer.sent[-1].body


def test_the_request_form_mails_the_admin_after_the_response(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer],
) -> None:
    client, app, _secret, _mailer = platform
    events: list[str] = []
    order = OrderMailer(events)
    attach_mail(app, order)
    token = token_of(client, "/teacher-request")
    body = urlencode({FIELD_NAME: token, "name": TEACHER_NAME, "email": TEACHER_EMAIL, "school": TEACHER_SCHOOL}).encode()

    status, page = asyncio.run(
        asgi_call(
            app,
            "POST",
            "/teacher-request",
            [
                (b"host", b"testserver"),
                (b"content-type", b"application/x-www-form-urlencoded"),
                (b"cookie", cookie_header(client)),
            ],
            body,
            events,
        )
    )

    assert status == 200
    assert RECEIVED in page.decode()
    assert events == ["body", "mail"]
    assert len(order.sent) == 1


def test_forgotten_password_mails_after_the_response(
    platform: tuple[TestClient, FastAPI, str, RecordingMailer], clock: FrozenClock
) -> None:
    client, app, secret, mailer = platform
    request_account(client)
    _admin(client, secret, clock)
    mailer.sent.clear()
    approve(client, app)
    client.cookies.clear()
    set_password_from_invitation(client, mailer)
    client.cookies.clear()
    events: list[str] = []
    order = OrderMailer(events)
    attach_mail(app, order)
    token = token_of(client, "/teacher/forgot-password")
    body = urlencode({FIELD_NAME: token, "email": TEACHER_EMAIL}).encode()

    status, page = asyncio.run(
        asgi_call(
            app,
            "POST",
            "/teacher/forgot-password",
            [
                (b"host", b"testserver"),
                (b"content-type", b"application/x-www-form-urlencoded"),
                (b"cookie", cookie_header(client)),
            ],
            body,
            events,
        )
    )

    assert status == 200
    assert "reset link was sent" in page.decode()
    assert events == ["body", "mail"]
    assert len(order.sent) == 1

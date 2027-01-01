"""Platform mode: sign-in with a password and a second factor, sessions, rate limits, admin pages, sign-out."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from livingpaper.application.totp import totp_code
from livingpaper.web.csrf import FIELD_NAME
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import (
    ADMIN_EMAIL,
    SESSION_COOKIE,
    FrozenClock,
    make_admin,
    platform_app,
    sign_in,
    started,
    token_of,
)

ADMIN_GET = (
    "/settings",
    "/settings/providers/missing",
    "/add",
    "/import",
    "/books/missing/export",
)
ADMIN_POST = (
    "/",
    "/add",
    "/import",
    "/settings",
    "/examples",
    "/books/missing",
    "/books/missing/characters/1",
    "/settings/providers/missing",
)


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def platform(make_app: AppFactory, clock: FrozenClock) -> Iterator[tuple[TestClient, str]]:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    created = make_admin(app)
    try:
        yield client, created.totp_secret
    finally:
        client.__exit__(None, None, None)


def test_platform_mode_shows_the_sign_in_page(platform: tuple[TestClient, str]) -> None:
    client, _ = platform
    page = client.get("/sign-in")

    assert page.status_code == 200
    assert "Sign in" in text_of(page.text)
    assert 'name="email"' in page.text
    assert 'name="password"' in page.text
    assert 'id="sign-in-code"' not in page.text
    assert FIELD_NAME in page.text


def test_sign_in_needs_the_password_and_the_totp_code(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform

    missing_code = sign_in(client, secret, clock, code="")
    wrong_password = sign_in(client, secret, clock, password="wrong-password")
    wrong_code = sign_in(client, secret, clock, code="000000")
    good = sign_in(client, secret, clock)

    assert missing_code.status_code == 302 and missing_code.headers["location"] == "/sign-in/code"
    assert SESSION_COOKIE not in missing_code.cookies
    assert wrong_password.status_code == 200
    assert wrong_code.status_code == 200
    assert "do not match" in text_of(wrong_password.text).lower() or "Sign-in failed" in text_of(wrong_password.text)
    assert good.status_code == 302
    assert SESSION_COOKIE in good.cookies
    settings = client.get("/settings")
    assert settings.status_code == 200


def test_an_unknown_email_gets_the_same_message_as_a_wrong_password(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform

    unknown = sign_in(client, secret, clock, email="nobody@example.com")
    shorter = sign_in(client, secret, clock, email="a@b.c")
    wrong = sign_in(client, secret, clock, password="wrong-password")

    assert unknown.status_code == 200
    assert shorter.status_code == 200
    assert text_of(unknown.text) == text_of(wrong.text)
    assert text_of(shorter.text) == text_of(wrong.text)
    assert ADMIN_EMAIL not in unknown.text
    assert "nobody@example.com" not in unknown.text or "do not match" in text_of(unknown.text).lower()


def test_a_totp_code_cannot_be_used_twice(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform
    code = totp_code(secret, clock.now())

    first = sign_in(client, secret, clock, code=code)
    client.cookies.clear()
    second = sign_in(client, secret, clock, code=code)

    assert first.status_code == 302
    assert second.status_code == 200
    assert client.get("/settings").status_code == 302


def test_an_unused_recovery_code_signs_in_once(make_app: AppFactory, clock: FrozenClock) -> None:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    created = make_admin(app)
    recovery = created.recovery_codes[0]
    try:
        first = sign_in(client, created.totp_secret, clock, recovery=recovery)
        assert first.status_code == 302
        client.cookies.clear()
        second = sign_in(client, created.totp_secret, clock, recovery=recovery)
        assert second.status_code == 200
    finally:
        client.__exit__(None, None, None)


def test_the_session_cookie_is_http_only_lax_and_holds_no_stored_id(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform
    answer = sign_in(client, secret, clock)
    header = answer.headers["set-cookie"].lower()
    cookie = answer.cookies[SESSION_COOKIE]

    assert "httponly" in header
    assert "samesite=lax" in header
    stored = client.app.state.admin_store.session_hashes()  # type: ignore[attr-defined]
    assert cookie not in stored
    assert stored


def test_the_session_cookie_is_secure_on_https(make_app: AppFactory, clock: FrozenClock) -> None:
    app = platform_app(make_app)
    client = TestClient(app, follow_redirects=False, base_url="https://testserver")
    with client:
        app.state.clock = clock
        created = make_admin(app)
        answer = sign_in(client, created.totp_secret, clock)

    assert "secure" in answer.headers["set-cookie"].lower()


def test_after_twelve_hours_the_admin_must_sign_in_again(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform
    assert sign_in(client, secret, clock).status_code == 302
    assert client.get("/settings").status_code == 200

    clock.advance(hours=12, seconds=1)

    answer = client.get("/settings")
    assert answer.status_code == 302
    assert answer.headers["location"].startswith("/sign-in")


def test_five_wrong_attempts_block_the_email_and_the_ip_for_fifteen_minutes(
    platform: tuple[TestClient, str], clock: FrozenClock
) -> None:
    client, secret = platform
    for _ in range(5):
        refused = sign_in(client, secret, clock, password="wrong-password")
        assert refused.status_code == 200

    blocked = sign_in(client, secret, clock)
    assert blocked.status_code == 200
    assert "15" in text_of(blocked.text) or "wait" in text_of(blocked.text).lower()
    assert client.get("/settings").status_code == 302

    clock.advance(minutes=15, seconds=1)
    opened = sign_in(client, secret, clock)
    assert opened.status_code == 302


@pytest.mark.parametrize("path", ADMIN_GET)
def test_each_admin_get_without_a_session_goes_to_sign_in(platform: tuple[TestClient, str], path: str) -> None:
    client, _ = platform
    answer = client.get(path)

    assert answer.status_code in {302, 403}
    if answer.status_code == 302:
        assert answer.headers["location"].startswith("/sign-in")


@pytest.mark.parametrize("path", ADMIN_POST)
def test_each_admin_post_without_a_session_is_refused(platform: tuple[TestClient, str], path: str) -> None:
    client, _ = platform
    token = token_of(client, "/")
    answer = client.post(path, data={FIELD_NAME: token})

    assert answer.status_code in {302, 403}
    if answer.status_code == 302:
        assert "/sign-in" in answer.headers.get("location", "")


def test_the_design_page_in_development_needs_the_admin(make_app: AppFactory, clock: FrozenClock) -> None:
    app = platform_app(make_app, environment="development")
    client = started(app)
    try:
        app.state.clock = clock
        make_admin(app)
        answer = client.get("/design")
        assert answer.status_code in {302, 403}
    finally:
        client.__exit__(None, None, None)


def test_the_redirect_after_sign_in_is_not_an_open_redirect(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform

    abroad = sign_in(client, secret, clock, next_url="https://evil.example")
    clock.advance(seconds=30)
    local = sign_in(client, secret, clock, next_url="/settings")

    assert abroad.status_code == 302
    assert abroad.headers["location"].startswith("/")
    assert "evil" not in abroad.headers["location"]
    assert local.headers["location"] == "/settings"


def test_sign_out_ends_the_session_on_the_server(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform
    assert sign_in(client, secret, clock).status_code == 302
    old = client.cookies[SESSION_COOKIE]
    token = token_of(client, "/settings")

    answer = client.post("/sign-out", data={FIELD_NAME: token})

    assert answer.status_code == 302
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, old)
    again = client.get("/settings")
    assert again.status_code == 302
    assert again.headers["location"].startswith("/sign-in")


def test_sign_in_issues_a_new_session_id(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform
    first = sign_in(client, secret, clock)
    first_id = first.cookies[SESSION_COOKIE]
    clock.advance(seconds=30)
    second = sign_in(client, secret, clock)
    second_id = second.cookies[SESSION_COOKIE]

    assert first_id != second_id
    client.cookies.clear()
    client.cookies.set(SESSION_COOKIE, first_id)
    assert client.get("/settings").status_code == 302


def test_concurrent_posts_cannot_reuse_one_totp_code(make_app: AppFactory, clock: FrozenClock) -> None:
    app = platform_app(make_app)
    first = started(app)
    second = TestClient(app, follow_redirects=False)
    second.__enter__()
    try:
        app.state.clock = clock
        created = make_admin(app)
        code = totp_code(created.totp_secret, clock.now())
        token_of(first)
        token_of(second)

        def attempt(client: TestClient) -> int:
            status: int = sign_in(client, created.totp_secret, clock, code=code).status_code
            return status

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(attempt, (first, second)))

        assert statuses.count(302) == 1
        assert statuses.count(200) == 1
    finally:
        first.__exit__(None, None, None)
        second.__exit__(None, None, None)


def test_concurrent_wrong_posts_still_lock_after_five(make_app: AppFactory, clock: FrozenClock) -> None:
    app = platform_app(make_app)
    clients = [TestClient(app, follow_redirects=False) for _ in range(8)]
    for client in clients:
        client.__enter__()
    probe = started(app)
    try:
        app.state.clock = clock
        created = make_admin(app)
        for client in clients:
            token_of(client)

        def fail(client: TestClient) -> None:
            sign_in(client, created.totp_secret, clock, password="wrong-password")

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(fail, clients))

        blocked = sign_in(probe, created.totp_secret, clock)
        assert blocked.status_code == 200
        assert "15" in text_of(blocked.text) or "wait" in text_of(blocked.text).lower()
    finally:
        probe.__exit__(None, None, None)
        for client in clients:
            client.__exit__(None, None, None)


def test_a_code_with_digits_of_another_alphabet_is_refused_like_a_wrong_code(
    platform: tuple[TestClient, str], clock: FrozenClock
) -> None:
    client, secret = platform

    answer = sign_in(client, secret, clock, code="\u00b2" * 6)

    assert answer.status_code == 200
    assert SESSION_COOKIE not in answer.cookies


def test_a_failed_sign_in_keeps_no_ip_address_in_clear(make_app: AppFactory, clock: FrozenClock) -> None:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    created = make_admin(app)
    try:
        sign_in(client, created.totp_secret, clock, password="wrong-password")
        with app.state.database.connect() as connection:
            keys = {str(row[0]) for row in connection.execute(text("SELECT lock_key FROM sign_in_lock"))}
    finally:
        client.__exit__(None, None, None)

    assert app.state.ip_hasher.hash_ip("testclient") in keys
    assert "testclient" not in keys


def _step(client: TestClient, data: dict[str, str]) -> Any:
    return client.post("/sign-in/code", data={FIELD_NAME: token_of(client, "/sign-in/code"), **data})


def test_the_admin_gives_the_code_on_a_second_page(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform
    first = sign_in(client, secret, clock, code="", next_url="/admin/alerts")
    page = client.get(first.headers["location"])
    closed = client.get("/settings")
    wrong = _step(client, {"code": "000000"})
    right = _step(client, {"code": totp_code(secret, clock.now()), "next": "/admin/alerts"})

    assert first.headers["location"] == "/sign-in/code?next=/admin/alerts"
    assert 'name="next" value="/admin/alerts"' in page.text
    assert closed.status_code == 302
    assert wrong.status_code == 200 and "This code is not right" in text_of(wrong.text)
    assert right.status_code == 302 and right.headers["location"] == "/admin/alerts"
    assert client.get("/settings").status_code == 200


def test_the_second_page_needs_the_password_first_and_waits_five_minutes(
    platform: tuple[TestClient, str], clock: FrozenClock
) -> None:
    client, secret = platform
    alone = client.get("/sign-in/code")
    client.cookies.set("lp_second_step", "forged", path="/sign-in")
    forged = client.post("/sign-in/code", data={FIELD_NAME: token_of(client), "code": totp_code(secret, clock.now())})
    client.cookies.clear()
    sign_in(client, secret, clock, code="")
    clock.advance(minutes=6)
    late = client.get("/sign-in/code")

    assert alone.headers["location"] == "/sign-in"
    assert forged.status_code == 302 and SESSION_COOKIE not in forged.cookies
    assert late.headers["location"] == "/sign-in"


def test_wrong_codes_lock_the_sign_in_even_when_the_password_is_given_again(
    platform: tuple[TestClient, str], clock: FrozenClock
) -> None:
    client, secret = platform
    for _ in range(5):
        sign_in(client, secret, clock, code="")
        last = _step(client, {"code": "000000"})
    again = sign_in(client, secret, clock, code="")

    assert "Too many attempts" in text_of(last.text)
    assert again.status_code == 200 and "Too many attempts" in text_of(again.text)


def test_wrong_tries_on_other_emails_do_not_tell_which_one_is_the_admin(platform: tuple[TestClient, str]) -> None:
    client, _ = platform

    def refusal(email: str) -> str:
        page = client.post("/sign-in", data={FIELD_NAME: token_of(client), "email": email, "password": "wrong-password"}).text
        return page[page.index('role="alert"') :].split("</div>")[0]

    for number in range(5):
        refusal(f"nobody{number}@example.com")

    assert refusal(ADMIN_EMAIL) == refusal("someone@example.com")
    assert "15" in refusal(ADMIN_EMAIL)

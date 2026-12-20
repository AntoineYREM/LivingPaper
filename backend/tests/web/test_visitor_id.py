"""PAPER-146 / PAPER-147: the visitor id cookie of platform mode."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from livingpaper.web.visitor_id import COOKIE_NAME, is_valid_visitor_id
from tests.web.conftest import AppFactory
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, sign_in, started

COOKIE = "lp_visitor"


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


def cookie_header(answer: object) -> str:
    headers = answer.headers  # type: ignore[attr-defined]
    return str(headers.get("set-cookie", "")) + "".join(headers.get_list("set-cookie"))


def test_a_visitor_in_platform_mode_receives_a_year_long_httponly_cookie(platform: tuple[TestClient, str]) -> None:
    client, _ = platform
    page = client.get("/")
    value = client.cookies.get(COOKIE_NAME)
    header = cookie_header(page).lower()

    assert page.status_code == 200
    assert value is not None and is_valid_visitor_id(value)
    assert COOKIE_NAME in cookie_header(page)
    assert "httponly" in header
    assert "samesite=lax" in header
    assert "max-age=31536000" in header
    assert "secure" not in header


def test_the_same_visitor_keeps_the_same_id(platform: tuple[TestClient, str]) -> None:
    client, _ = platform
    client.get("/")
    first = client.cookies.get(COOKIE_NAME)
    client.get("/examples")
    second = client.cookies.get(COOKIE_NAME)

    assert first == second


def test_an_invalid_visitor_cookie_is_replaced(platform: tuple[TestClient, str]) -> None:
    client, _ = platform
    client.cookies.set(COOKIE_NAME, "not-a-valid-visitor-id")
    answer = client.get("/")
    header = cookie_header(answer)
    start = header.index(f"{COOKIE_NAME}=") + len(f"{COOKIE_NAME}=")
    value = header[start : header.index(";", start)]

    assert is_valid_visitor_id(value)
    assert value != "not-a-valid-visitor-id"


def test_personal_mode_sets_no_visitor_cookie(client: TestClient) -> None:
    page = client.get("/")

    assert COOKIE_NAME not in cookie_header(page)
    assert client.cookies.get(COOKIE_NAME) is None


def test_the_admin_does_not_receive_a_visitor_cookie(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform
    assert sign_in(client, secret, clock).status_code == 302
    client.cookies.pop(COOKIE_NAME, None)
    page = client.get("/admin")

    assert page.status_code == 200
    assert COOKIE_NAME not in cookie_header(page)


def test_https_marks_the_visitor_cookie_secure(make_app: AppFactory) -> None:
    app = platform_app(make_app)
    with TestClient(app, base_url="https://testserver", follow_redirects=False) as client:
        page = client.get("/")
        header = cookie_header(page).lower()

    assert "secure" in header


def test_personal_mode_page_cookies_hold_no_visitor_id(client: TestClient) -> None:
    page = client.get("/")

    assert COOKIE not in page.cookies
    assert COOKIE not in client.cookies


def test_a_visitor_receives_a_visitor_cookie(platform: tuple[TestClient, str]) -> None:
    client, _ = platform

    page = client.get("/")
    cookie = page.cookies.get(COOKIE) or client.cookies.get(COOKIE)

    assert cookie is not None
    assert len(cookie) == 43
    header = page.headers.get("set-cookie", "")
    assert COOKIE in header
    assert "HttpOnly" in header
    assert "SameSite=Lax" in header or "samesite=lax" in header.lower()
    assert "Max-Age=31536000" in header or "max-age=31536000" in header.lower()


def test_an_invalid_visitor_cookie_is_replaced_on_the_page(platform: tuple[TestClient, str]) -> None:
    client, _ = platform
    client.cookies.set(COOKIE, "not-a-valid-visitor-id")

    page = client.get("/")
    cookie = page.cookies.get(COOKIE) or client.cookies.get(COOKIE)

    assert cookie is not None
    assert cookie != "not-a-valid-visitor-id"
    assert len(cookie) == 43


def test_the_admin_settings_page_does_not_receive_a_visitor_cookie(platform: tuple[TestClient, str], clock: FrozenClock) -> None:
    client, secret = platform
    assert sign_in(client, secret, clock).status_code == 302
    client.cookies.delete(COOKIE)

    page = client.get("/settings")

    assert COOKIE not in page.cookies

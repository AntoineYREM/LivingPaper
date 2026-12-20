"""The visitor id of platform mode: a cookie set only for visitors, validated when it comes back."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.web.conftest import AppFactory
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, sign_in, started

COOKIE = "lp_visitor"


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def platform(make_app: AppFactory, clock: FrozenClock) -> Iterator[tuple[TestClient, FastAPI, str]]:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    created = make_admin(app)
    try:
        yield client, app, created.totp_secret
    finally:
        client.__exit__(None, None, None)


def test_personal_mode_sets_no_visitor_cookie(client: TestClient) -> None:
    page = client.get("/")

    assert COOKIE not in page.cookies
    assert COOKIE not in client.cookies


def test_a_visitor_receives_a_visitor_cookie(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, _, _ = platform

    page = client.get("/")
    cookie = page.cookies.get(COOKIE) or client.cookies.get(COOKIE)

    assert cookie is not None
    assert len(cookie) == 43
    header = page.headers.get("set-cookie", "")
    assert COOKIE in header
    assert "HttpOnly" in header
    assert "SameSite=Lax" in header or "samesite=lax" in header.lower()
    assert "Max-Age=31536000" in header or "max-age=31536000" in header.lower()


def test_an_invalid_visitor_cookie_is_replaced(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, _, _ = platform
    client.cookies.set(COOKIE, "not-a-valid-visitor-id")

    page = client.get("/")
    cookie = page.cookies.get(COOKIE) or client.cookies.get(COOKIE)

    assert cookie is not None
    assert cookie != "not-a-valid-visitor-id"
    assert len(cookie) == 43


def test_the_admin_does_not_receive_a_visitor_cookie(platform: tuple[TestClient, FastAPI, str], clock: FrozenClock) -> None:
    client, _, secret = platform
    assert sign_in(client, secret, clock).status_code == 302
    client.cookies.delete(COOKIE)

    page = client.get("/settings")

    assert COOKIE not in page.cookies

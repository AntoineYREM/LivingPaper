"""Helpers for the tests of platform mode: an application, its admin, and a signed-in client."""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.application.admin_account import create_admin
from livingpaper.application.totp import totp_code
from livingpaper.infrastructure.argon2_passwords import Argon2Passwords
from livingpaper.web.csrf import COOKIE_NAME, FIELD_NAME
from tests.web.conftest import AppFactory

ADMIN_EMAIL = "owner@example.com"
ADMIN_PASSWORD = "a-long-password"
SESSION_COOKIE = "lp_session"


class FrozenClock:
    def __init__(self, now: datetime | None = None) -> None:
        self._now = now or datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, **delta: float) -> None:
        self._now = self._now + timedelta(**delta)

    def set(self, moment: datetime) -> None:
        self._now = moment


def platform_app(make_app: AppFactory, **changes: object) -> FastAPI:
    app = make_app(mode="platform", **changes)
    from tests.moderation_fakes import AllowingModerator

    app.state.moderator = AllowingModerator()
    return app


def started(app: FastAPI) -> TestClient:
    client = TestClient(app, follow_redirects=False)
    client.__enter__()
    return client


def make_admin(app: FastAPI) -> Any:
    return create_admin(app.state.admin_store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)


def token_of(client: TestClient, path: str = "/sign-in") -> str:
    page = client.get(path)
    marker = f'name="{FIELD_NAME}" value="'
    if marker in page.text:
        start = page.text.index(marker) + len(marker)
        return page.text[start : page.text.index('"', start)]
    token = client.cookies.get(COOKIE_NAME)
    if token:
        return token
    home = client.get("/").text
    start = home.index(marker) + len(marker)
    return home[start : home.index('"', start)]


def sign_in(
    client: TestClient,
    secret: str,
    clock: FrozenClock,
    email: str = ADMIN_EMAIL,
    password: str = ADMIN_PASSWORD,
    code: str | None = None,
    recovery: str | None = None,
    next_url: str | None = None,
) -> Any:
    token = token_of(client)
    data = {
        FIELD_NAME: token,
        "email": email,
        "password": password,
        "code": code if code is not None else totp_code(secret, clock.now()),
    }
    if recovery is not None:
        data["recovery"] = recovery
        data["code"] = ""
    address = "/sign-in" if next_url is None else f"/sign-in?next={next_url}"
    return client.post(address, data=data)

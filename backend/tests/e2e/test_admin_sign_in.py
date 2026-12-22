"""PAPER-144: the admin signs in with a password and a code, reaches the settings, and signs out."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, expect

from livingpaper.application.admin_account import create_admin
from livingpaper.application.totp import totp_code
from livingpaper.infrastructure.argon2_passwords import Argon2Passwords
from livingpaper.persistence.database import migrate
from livingpaper.web.app import create_app
from livingpaper.web.config import Settings
from tests.e2e.conftest import DESKTOP, EXAMPLES, PHONE, start_uvicorn, stop_uvicorn

ADMIN_EMAIL = "owner@example.com"
ADMIN_PASSWORD = "a-long-password"


@pytest.fixture
def platform_url(tmp_path: Path) -> Iterator[tuple[str, str]]:
    data = tmp_path / "data"
    app = create_app(Settings(data_directory=data, examples_directory=EXAMPLES, environment="production", mode="platform"))
    migrate(app.state.database)
    created = create_admin(app.state.admin_store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)
    server, thread, url = start_uvicorn(app)
    yield url, created.totp_secret
    stop_uvicorn(server, thread, app)


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_the_admin_signs_in_opens_the_settings_and_signs_out(
    browser: Browser, platform_url: tuple[str, str], viewport: dict[str, Any]
) -> None:
    url, secret = platform_url
    context = browser.new_context(base_url=url, locale="en-US", **viewport)
    page = context.new_page()
    page.set_default_timeout(30_000)
    try:
        page.goto("/settings")
        expect(page).to_have_url(re.compile(r"/sign-in"))

        page.locator("#sign-in-email").fill(ADMIN_EMAIL)
        page.locator("#sign-in-password").fill(ADMIN_PASSWORD)
        page.get_by_role("button", name="Sign in").click()
        page.locator("#sign-in-code").fill(totp_code(secret))
        page.get_by_role("button", name="Sign in").click()

        page.goto("/settings")
        expect(page.locator("h1")).to_have_text("Settings")

        page.get_by_role("button", name="Sign out").click()
        page.goto("/settings")
        expect(page).to_have_url(re.compile(r"/sign-in"))
    finally:
        context.close()

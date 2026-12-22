"""PAPER-152: a teacher asks, the admin approves, the invitation sets a password, the teacher is signed in."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, expect

from livingpaper.application.admin_account import create_admin
from livingpaper.application.mail_service import MailService
from livingpaper.application.totp import totp_code
from livingpaper.infrastructure.argon2_passwords import Argon2Passwords
from livingpaper.persistence.database import migrate, open_sessions
from livingpaper.persistence.sql_link_tokens import SqlLinkTokens
from livingpaper.web.app import create_app
from livingpaper.web.config import Settings
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.mail_texts import CatalogMailTexts
from tests.e2e.conftest import DESKTOP, EXAMPLES, PHONE, start_uvicorn, stop_uvicorn
from tests.mail_fakes import RecordingMailer

ADMIN_EMAIL = "owner@example.com"
ADMIN_PASSWORD = "a-long-password"
TEACHER_EMAIL = "ada@example.com"
TEACHER_PASSWORD = "a-teacher-password"


@pytest.fixture
def teacher_site(tmp_path: Path) -> Iterator[tuple[str, str, RecordingMailer]]:
    data = tmp_path / "data"
    app = create_app(Settings(data_directory=data, examples_directory=EXAMPLES, environment="production", mode="platform"))
    migrate(app.state.database)
    created = create_admin(app.state.admin_store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)
    mailer = RecordingMailer()
    catalog = TranslationCatalog.load(Settings().translations_directory)
    server, thread, public = start_uvicorn(app)
    app.state.mail = MailService(
        mailer,
        SqlLinkTokens(open_sessions(app.state.database)),
        CatalogMailTexts(catalog),
        app.state.clock,
        public,
    )
    yield public, created.totp_secret, mailer
    stop_uvicorn(server, thread, app)


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_a_teacher_asks_is_approved_sets_a_password_and_is_signed_in(
    browser: Browser, teacher_site: tuple[str, str, RecordingMailer], viewport: dict[str, Any]
) -> None:
    url, secret, mailer = teacher_site
    context = browser.new_context(base_url=url, locale="en-US", **viewport)
    page = context.new_page()
    page.set_default_timeout(30_000)
    try:
        page.goto("/")
        page.locator("#main").get_by_role("link", name="I am a teacher").click()
        page.locator("#teacher-name").fill("Ada Lovelace")
        page.locator("#teacher-email").fill(TEACHER_EMAIL)
        page.locator("#teacher-school").fill("West School")
        page.get_by_role("button", name="Send the request").click()
        expect(page.get_by_text("Your request was received")).to_be_visible()

        page.goto("/sign-in")
        page.locator("#sign-in-email").fill(ADMIN_EMAIL)
        page.locator("#sign-in-password").fill(ADMIN_PASSWORD)
        page.get_by_role("button", name="Sign in").click()
        page.locator("#sign-in-code").fill(totp_code(secret))
        page.get_by_role("button", name="Sign in").click()
        page.goto("/admin/teacher-requests")
        page.get_by_role("button", name="Approve").click()
        page.get_by_role("button", name="Sign out").click()

        invitation = next(
            mail.body for mail in mailer.sent if "invitation" in mail.body.lower() or "password" in mail.body.lower()
        )
        link = next(part for part in invitation.split() if "token=" in part)
        page.goto(link)
        page.locator("#set-password").fill(TEACHER_PASSWORD)
        page.locator("#set-password-confirm").fill(TEACHER_PASSWORD)
        page.get_by_role("button", name="Save the password").click()

        page.goto("/teacher")
        expect(page.locator("h1")).to_contain_text("Ada Lovelace")
        expect(page.get_by_text("You have no class yet")).to_be_visible()
        page.locator("#main").get_by_role("button", name="Sign out").click()
        page.goto("/teacher")
        expect(page).to_have_url(re.compile(r"/sign-in"))
    finally:
        context.close()

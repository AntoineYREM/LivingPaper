"""PAPER-152: a teacher asks, the admin approves, the invitation sets a password, the teacher is signed in."""

import gc
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import Browser, Page, expect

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
from tests.e2e.conftest import DESKTOP, EXAMPLES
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
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("The application did not start.")
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    public = f"http://127.0.0.1:{port}"
    app.state.mail = MailService(
        mailer,
        SqlLinkTokens(open_sessions(app.state.database)),
        CatalogMailTexts(catalog),
        app.state.clock,
        public,
    )
    yield public, created.totp_secret, mailer
    server.should_exit = True
    thread.join(timeout=20)
    gc.collect()


@pytest.fixture
def teacher_page(browser: Browser, teacher_site: tuple[str, str, RecordingMailer]) -> Iterator[Page]:
    url, _secret, _mailer = teacher_site
    context = browser.new_context(base_url=url, locale="en-US", **DESKTOP)
    opened = context.new_page()
    opened.set_default_timeout(30_000)
    yield opened
    context.close()


def test_a_teacher_asks_is_approved_sets_a_password_and_is_signed_in(
    teacher_page: Page, teacher_site: tuple[str, str, RecordingMailer]
) -> None:
    _url, secret, mailer = teacher_site
    teacher_page.goto("/")
    teacher_page.locator("#main").get_by_role("link", name="I am a teacher").click()
    teacher_page.locator("#teacher-name").fill("Ada Lovelace")
    teacher_page.locator("#teacher-email").fill(TEACHER_EMAIL)
    teacher_page.locator("#teacher-school").fill("West School")
    teacher_page.get_by_role("button", name="Send the request").click()
    expect(teacher_page.get_by_text("Your request was received")).to_be_visible()

    teacher_page.goto("/sign-in")
    teacher_page.locator("#sign-in-email").fill(ADMIN_EMAIL)
    teacher_page.locator("#sign-in-password").fill(ADMIN_PASSWORD)
    teacher_page.locator("#sign-in-code").fill(totp_code(secret))
    teacher_page.get_by_role("button", name="Sign in").click()
    teacher_page.goto("/admin/teacher-requests")
    teacher_page.get_by_role("button", name="Approve").click()
    teacher_page.get_by_role("button", name="Sign out").click()

    invitation = next(mail.body for mail in mailer.sent if "invitation" in mail.body.lower() or "password" in mail.body.lower())
    link = next(part for part in invitation.split() if "token=" in part)
    teacher_page.goto(link)
    teacher_page.locator("#set-password").fill(TEACHER_PASSWORD)
    teacher_page.locator("#set-password-confirm").fill(TEACHER_PASSWORD)
    teacher_page.get_by_role("button", name="Save the password").click()

    teacher_page.goto("/teacher")
    expect(teacher_page.locator("h1")).to_contain_text("Ada Lovelace")
    expect(teacher_page.get_by_text("Your classes will appear here")).to_be_visible()
    teacher_page.locator("#main").get_by_role("button", name="Sign out").click()
    teacher_page.goto("/teacher")
    expect(teacher_page).to_have_url(re.compile(r"/teacher/sign-in"))

"""PAPER-153: a teacher creates a class with two books and gets its code."""

import json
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
FIRST_BOOK = "Le Malade imaginaire"
SECOND_BOOK = "A Second Book"


def _two_examples(folder: Path) -> Path:
    # The shipped examples hold large passages: two small finished books are enough to offer a class.
    folder.mkdir()
    source = json.loads((EXAMPLES / "le-malade-imaginaire.json").read_text(encoding="utf-8"))
    (folder / "first.json").write_text(json.dumps(source), encoding="utf-8")
    source["id"] = "a-second-book"
    source["title"] = SECOND_BOOK
    (folder / "second.json").write_text(json.dumps(source), encoding="utf-8")
    return folder


@pytest.fixture
def class_site(tmp_path: Path) -> Iterator[tuple[str, str, RecordingMailer]]:
    data = tmp_path / "data"
    app = create_app(
        Settings(
            data_directory=data,
            examples_directory=_two_examples(tmp_path / "examples"),
            environment="production",
            mode="platform",
        )
    )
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
def test_a_teacher_creates_a_class_with_two_books_and_sees_its_code(
    browser: Browser, class_site: tuple[str, str, RecordingMailer], viewport: dict[str, Any]
) -> None:
    url, secret, mailer = class_site
    context = browser.new_context(base_url=url, locale="en-US", **viewport)
    page = context.new_page()
    page.set_default_timeout(30_000)
    try:
        page.goto("/teacher-request")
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
        page.goto("/admin/offer")
        page.get_by_role("button", name=f"Offer {FIRST_BOOK} to classes").click()
        page.get_by_role("button", name=f"Offer {SECOND_BOOK} to classes").click()
        page.goto("/admin/teacher-requests")
        page.get_by_role("button", name="Approve").click()
        page.get_by_role("button", name="Sign out").click()

        invitation = next(mail.body for mail in mailer.sent if "token=" in mail.body)
        link = next(part for part in invitation.split() if "token=" in part)
        page.goto(link)
        page.locator("#set-password").fill(TEACHER_PASSWORD)
        page.locator("#set-password-confirm").fill(TEACHER_PASSWORD)
        page.get_by_role("button", name="Save the password").click()

        page.goto("/teacher")
        page.locator("#class-name").fill("4e B")
        page.get_by_role("checkbox", name=FIRST_BOOK).check()
        page.get_by_role("checkbox", name=SECOND_BOOK).check()
        page.get_by_role("button", name="Create the class").click()
        expect(page.get_by_text("Tick that you informed your students")).to_be_visible()

        page.locator("#class-name").fill("4e B")
        page.get_by_role("checkbox", name=FIRST_BOOK).check()
        page.get_by_role("checkbox", name=SECOND_BOOK).check()
        page.locator("#class-informed").check()
        page.get_by_role("button", name="Create the class").click()
        expect(page.locator("h1")).to_have_text("4e B")
        code = page.locator("[data-class-code]").inner_text()
        assert re.fullmatch(r"[A-HJ-NP-Z2-9]{6}", code.strip())
        expect(page.get_by_role("contentinfo").get_by_role("link", name="Privacy")).to_be_visible()
    finally:
        context.close()

"""PAPER-153: a teacher creates a class with two books and gets its code."""

import gc
import json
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
def class_page(browser: Browser, class_site: tuple[str, str, RecordingMailer]) -> Iterator[Page]:
    url, _secret, _mailer = class_site
    context = browser.new_context(base_url=url, locale="en-US", **DESKTOP)
    opened = context.new_page()
    opened.set_default_timeout(30_000)
    yield opened
    context.close()


def test_a_teacher_creates_a_class_with_two_books_and_sees_its_code(
    class_page: Page, class_site: tuple[str, str, RecordingMailer]
) -> None:
    _url, secret, mailer = class_site
    class_page.goto("/teacher-request")
    class_page.locator("#teacher-name").fill("Ada Lovelace")
    class_page.locator("#teacher-email").fill(TEACHER_EMAIL)
    class_page.locator("#teacher-school").fill("West School")
    class_page.get_by_role("button", name="Send the request").click()
    expect(class_page.get_by_text("Your request was received")).to_be_visible()

    class_page.goto("/sign-in")
    class_page.locator("#sign-in-email").fill(ADMIN_EMAIL)
    class_page.locator("#sign-in-password").fill(ADMIN_PASSWORD)
    class_page.locator("#sign-in-code").fill(totp_code(secret))
    class_page.get_by_role("button", name="Sign in").click()
    class_page.goto("/admin")
    class_page.get_by_role("button", name=f"Offer {FIRST_BOOK} to classes").click()
    class_page.get_by_role("button", name=f"Offer {SECOND_BOOK} to classes").click()
    class_page.goto("/admin/teacher-requests")
    class_page.get_by_role("button", name="Approve").click()
    class_page.get_by_role("button", name="Sign out").click()

    invitation = next(mail.body for mail in mailer.sent if "token=" in mail.body)
    link = next(part for part in invitation.split() if "token=" in part)
    class_page.goto(link)
    class_page.locator("#set-password").fill(TEACHER_PASSWORD)
    class_page.locator("#set-password-confirm").fill(TEACHER_PASSWORD)
    class_page.get_by_role("button", name="Save the password").click()

    class_page.goto("/teacher")
    class_page.locator("#class-name").fill("4e B")
    class_page.get_by_label(FIRST_BOOK).check()
    class_page.get_by_label(SECOND_BOOK).check()
    class_page.get_by_role("button", name="Create the class").click()
    expect(class_page.get_by_text("Tick that you informed your students")).to_be_visible()

    class_page.locator("#class-name").fill("4e B")
    class_page.get_by_label(FIRST_BOOK).check()
    class_page.get_by_label(SECOND_BOOK).check()
    class_page.locator("#class-informed").check()
    class_page.get_by_role("button", name="Create the class").click()
    expect(class_page.get_by_text("4e B")).to_be_visible()
    code = class_page.locator("[data-class-code]").inner_text()
    assert re.fullmatch(r"[A-HJ-NP-Z2-9]{6}", code.strip())
    expect(class_page.get_by_role("contentinfo").get_by_role("link", name="Privacy")).to_be_visible()

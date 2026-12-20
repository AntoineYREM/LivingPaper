"""PAPER-154: Julie joins with the class code, chats, comes back with her code, and the teacher sees her."""

import gc
import json
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn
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
from tests.e2e.conftest import DESKTOP, EXAMPLES
from tests.e2e.fake_llm import REPLY, FakeLlm
from tests.mail_fakes import RecordingMailer

ADMIN_EMAIL = "owner@example.com"
ADMIN_PASSWORD = "a-long-password"
TEACHER_EMAIL = "ada@example.com"
TEACHER_PASSWORD = "a-teacher-password"
BOOK = "Le Malade imaginaire"


def _one_example(folder: Path) -> Path:
    folder.mkdir()
    source = json.loads((EXAMPLES / "le-malade-imaginaire.json").read_text(encoding="utf-8"))
    (folder / "first.json").write_text(json.dumps(source), encoding="utf-8")
    return folder


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    fake = FakeLlm()
    yield fake
    fake.close()


@pytest.fixture
def student_site(tmp_path: Path, llm: FakeLlm) -> Iterator[tuple[str, str, RecordingMailer]]:
    data = tmp_path / "data"
    app = create_app(
        Settings(
            data_directory=data,
            examples_directory=_one_example(tmp_path / "examples"),
            environment="production",
            mode="platform",
        )
    )
    from tests.moderation_fakes import AllowingModerator

    app.state.moderator = AllowingModerator()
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


def test_julie_joins_chats_comes_back_and_the_teacher_sees_her(
    browser: Browser, student_site: tuple[str, str, RecordingMailer], llm: FakeLlm
) -> None:
    url, secret, mailer = student_site
    context = browser.new_context(base_url=url, locale="en-US", **DESKTOP)
    page = context.new_page()
    page.set_default_timeout(30_000)

    page.goto("/teacher-request")
    page.locator("#teacher-name").fill("Ada Lovelace")
    page.locator("#teacher-email").fill(TEACHER_EMAIL)
    page.locator("#teacher-school").fill("West School")
    page.get_by_role("button", name="Send the request").click()
    expect(page.get_by_text("Your request was received")).to_be_visible()

    page.goto("/sign-in")
    page.locator("#sign-in-email").fill(ADMIN_EMAIL)
    page.locator("#sign-in-password").fill(ADMIN_PASSWORD)
    page.locator("#sign-in-code").fill(totp_code(secret))
    page.get_by_role("button", name="Sign in").click()
    page.goto("/settings?add=other")
    page.locator("#add-name").fill("Fake provider")
    page.locator("#add-url").fill(llm.base_url)
    page.locator("#add-key").fill("test-key-not-a-secret")
    page.get_by_role("button", name="Connect and see the models").click()
    page.get_by_role("button", name="Keep fake-model").click()
    expect(page.get_by_text("fake-model was kept.")).to_be_visible()
    page.goto("/admin")
    page.locator("#class-model").select_option(label="fake-model")
    page.get_by_role("button", name="Save the models").click()
    page.get_by_role("button", name=f"Offer {BOOK} to classes").click()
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
    page.get_by_label(BOOK).check()
    page.locator("#class-informed").check()
    page.get_by_role("button", name="Create the class").click()
    class_code = page.locator("[data-class-code]").inner_text().strip()
    page.get_by_role("banner").get_by_role("button", name="Sign out").click()
    context.close()

    first = browser.new_context(base_url=url, locale="en-US", **DESKTOP)
    julie = first.new_page()
    julie.set_default_timeout(30_000)
    julie.goto("/class")
    julie.locator("#class-code").fill(class_code)
    julie.locator("#student-name").fill("Julie M.")
    julie.get_by_role("button", name="Continue").click()
    expect(julie.get_by_text("Write it down")).to_be_visible()
    student_code = julie.locator("[data-student-code]").inner_text().strip()
    assert re.fullmatch(r"\d{4}", student_code)
    julie.get_by_role("link", name="See the books").click()
    julie.get_by_role("link", name=BOOK).click()
    julie.get_by_role("link", name=re.compile(r"^Chat with ")).first.click()
    julie.locator("#chat-message").fill("Hello")
    julie.get_by_role("button", name="Send").click()
    expect(julie.get_by_text(REPLY)).to_be_visible()
    first_id = julie.evaluate("() => new URL(window.location.href).searchParams.get('conversation')")
    julie.locator("#chat-message").fill("Again")
    julie.get_by_role("button", name="Send").click()
    expect(julie.get_by_text("Hello")).to_be_visible()
    expect(julie.locator("#chat-log")).to_contain_text("Again")
    second_id = julie.evaluate("() => new URL(window.location.href).searchParams.get('conversation')")
    assert first_id and first_id == second_id
    first.close()

    second = browser.new_context(base_url=url, locale="en-US", **DESKTOP)
    back = second.new_page()
    back.set_default_timeout(30_000)
    back.goto("/class")
    back.locator("#class-code").fill(class_code)
    back.locator("#student-name").fill("Julie M.")
    back.get_by_role("button", name="Continue").click()
    back.locator("#student-code").fill(student_code)
    back.get_by_role("button", name="Enter").click()
    back.locator("#main").get_by_role("link", name="My conversations").click()
    expect(back.get_by_text(BOOK)).to_be_visible()
    back.locator("a.contents__title").first.click()
    expect(back.get_by_text("Hello")).to_be_visible()
    back.locator("#chat-message").fill("Again")
    back.get_by_role("button", name="Send").click()
    expect(back.get_by_text(REPLY)).to_be_visible()
    second.close()

    teacher = browser.new_context(base_url=url, locale="en-US", **DESKTOP)
    seen = teacher.new_page()
    seen.set_default_timeout(30_000)
    seen.goto("/teacher/sign-in")
    seen.locator("#teacher-sign-in-email").fill(TEACHER_EMAIL)
    seen.locator("#teacher-sign-in-password").fill(TEACHER_PASSWORD)
    seen.get_by_role("button", name="Sign in").click()
    seen.get_by_role("link", name="4e B").click()
    expect(seen.get_by_text("Julie M.")).to_be_visible()
    expect(seen.locator("[data-student-code]")).to_have_text(student_code)
    teacher.close()

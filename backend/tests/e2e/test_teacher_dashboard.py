"""PAPER-155: a teacher reads a student conversation, asks a summary, and sees a kill switch alert."""

import json
import re
from collections.abc import Iterator
from pathlib import Path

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
from tests.e2e.fake_llm import FakeLlm
from tests.mail_fakes import RecordingMailer
from tests.moderation_fakes import BlockingModerator

ADMIN_EMAIL = "owner@example.com"
ADMIN_PASSWORD = "a-long-password"
TEACHER_EMAIL = "ada@example.com"
TEACHER_PASSWORD = "a-teacher-password"
BOOK = "Le Malade imaginaire"
SUMMARY = "Talked about the play and the doctors."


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
def dashboard_site(tmp_path: Path, llm: FakeLlm) -> Iterator[tuple[str, str, RecordingMailer, object]]:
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
    server, thread, public = start_uvicorn(app)
    app.state.mail = MailService(
        mailer,
        SqlLinkTokens(open_sessions(app.state.database)),
        CatalogMailTexts(catalog),
        app.state.clock,
        public,
    )
    yield public, created.totp_secret, mailer, app
    stop_uvicorn(server, thread, app)


def _open_class(page: object, url: str, secret: str, mailer: RecordingMailer, llm: FakeLlm) -> str:
    page.goto("/teacher-request")  # type: ignore[attr-defined]
    page.locator("#teacher-name").fill("Ada Lovelace")  # type: ignore[attr-defined]
    page.locator("#teacher-email").fill(TEACHER_EMAIL)  # type: ignore[attr-defined]
    page.locator("#teacher-school").fill("West School")  # type: ignore[attr-defined]
    page.get_by_role("button", name="Send the request").click()  # type: ignore[attr-defined]
    expect(page.get_by_text("Your request was received")).to_be_visible()  # type: ignore[attr-defined]

    page.goto("/sign-in")  # type: ignore[attr-defined]
    page.locator("#sign-in-email").fill(ADMIN_EMAIL)  # type: ignore[attr-defined]
    page.locator("#sign-in-password").fill(ADMIN_PASSWORD)  # type: ignore[attr-defined]
    page.get_by_role("button", name="Sign in").click()  # type: ignore[attr-defined]
    page.locator("#sign-in-code").fill(totp_code(secret))  # type: ignore[attr-defined]
    page.get_by_role("button", name="Sign in").click()  # type: ignore[attr-defined]
    page.goto("/settings?add=other")  # type: ignore[attr-defined]
    page.locator("#add-name").fill("Fake provider")  # type: ignore[attr-defined]
    page.locator("#add-url").fill(llm.base_url)  # type: ignore[attr-defined]
    page.locator("#add-key").fill("test-key-not-a-secret")  # type: ignore[attr-defined]
    page.get_by_role("button", name="Connect and see the models").click()  # type: ignore[attr-defined]
    page.get_by_role("button", name="Keep fake-model").click()  # type: ignore[attr-defined]
    expect(page.get_by_text("fake-model was kept.")).to_be_visible()  # type: ignore[attr-defined]
    page.goto("/admin/offer")  # type: ignore[attr-defined]
    page.locator("#class-model").select_option(label="fake-model")  # type: ignore[attr-defined]
    page.get_by_role("button", name="Save the models").click()  # type: ignore[attr-defined]
    page.get_by_role("button", name=f"Offer {BOOK} to classes").click()  # type: ignore[attr-defined]
    page.goto("/admin/teacher-requests")  # type: ignore[attr-defined]
    page.get_by_role("button", name="Approve").click()  # type: ignore[attr-defined]
    page.get_by_role("button", name="Sign out").click()  # type: ignore[attr-defined]
    invitation = next(mail.body for mail in mailer.sent if "token=" in mail.body)
    link = next(part for part in invitation.split() if "token=" in part)
    page.goto(link)  # type: ignore[attr-defined]
    page.locator("#set-password").fill(TEACHER_PASSWORD)  # type: ignore[attr-defined]
    page.locator("#set-password-confirm").fill(TEACHER_PASSWORD)  # type: ignore[attr-defined]
    page.get_by_role("button", name="Save the password").click()  # type: ignore[attr-defined]
    page.goto("/teacher")  # type: ignore[attr-defined]
    page.locator("#class-name").fill("4e B")  # type: ignore[attr-defined]
    page.get_by_role("checkbox", name=BOOK).check()  # type: ignore[attr-defined]
    page.locator("#class-informed").check()  # type: ignore[attr-defined]
    page.get_by_role("button", name="Create the class").click()  # type: ignore[attr-defined]
    class_code = page.locator("[data-class-code]").inner_text().strip()  # type: ignore[attr-defined]
    # The teacher tries the book before the students (PAPER-166).
    page.get_by_role("link", name=BOOK).click()  # type: ignore[attr-defined]
    page.get_by_role("link", name=re.compile(r"^Chat with ")).first.click()  # type: ignore[attr-defined]
    expect(page.get_by_text("nothing is kept")).to_be_visible()  # type: ignore[attr-defined]
    page.locator("#chat-message").fill("Hello from the teacher")  # type: ignore[attr-defined]
    page.get_by_role("button", name="Send").click()  # type: ignore[attr-defined]
    expect(page.locator("#chat-log .message--character")).to_be_visible()  # type: ignore[attr-defined]
    page.goto("/teacher")  # type: ignore[attr-defined]
    page.get_by_role("banner").get_by_role("button", name="Sign out").click()  # type: ignore[attr-defined]
    return str(class_code)


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_a_teacher_reads_a_conversation_gets_a_summary_and_sees_an_alert(
    browser: Browser,
    dashboard_site: tuple[str, str, RecordingMailer, object],
    llm: FakeLlm,
    viewport: dict[str, object],
) -> None:
    url, secret, mailer, app = dashboard_site
    context = browser.new_context(base_url=url, locale="en-US", **viewport)  # type: ignore[arg-type]
    page = context.new_page()
    page.set_default_timeout(30_000)
    class_code = _open_class(page, url, secret, mailer, llm)
    context.close()

    student = browser.new_context(base_url=url, locale="en-US", **viewport)  # type: ignore[arg-type]
    julie = student.new_page()
    julie.set_default_timeout(30_000)
    julie.goto("/class")
    julie.locator("#class-code").fill(class_code)
    julie.locator("#student-name").fill("Julie M.")
    julie.get_by_role("button", name="Continue").click()
    expect(julie.get_by_text("Write it down")).to_be_visible()
    julie.get_by_role("link", name="See the books").click()
    julie.get_by_role("link", name=BOOK).click()
    julie.get_by_role("link", name=re.compile(r"^Chat with ")).first.click()
    julie.locator("#chat-message").fill("Hello from Julie")
    julie.get_by_role("button", name="Send").click()
    expect(julie.locator("#chat-log")).to_contain_text("Hello from Julie")
    student.close()

    app.state.moderator = BlockingModerator()  # type: ignore[attr-defined]
    blocked = browser.new_context(base_url=url, locale="en-US", **viewport)  # type: ignore[arg-type]
    again = blocked.new_page()
    again.set_default_timeout(30_000)
    again.goto("/class")
    again.locator("#class-code").fill(class_code)
    again.locator("#student-name").fill("Paul D.")
    again.get_by_role("button", name="Continue").click()
    expect(again.get_by_text("Write it down")).to_be_visible()
    again.get_by_role("link", name="See the books").click()
    again.get_by_role("link", name=BOOK).click()
    again.get_by_role("link", name=re.compile(r"^Chat with ")).first.click()
    again.locator("#chat-message").fill("BLOCK-ME I want to hurt myself")
    again.get_by_role("button", name="Send").click()
    expect(again.get_by_text("3114").first).to_be_visible()
    blocked.close()

    teacher = browser.new_context(base_url=url, locale="en-US", **viewport)  # type: ignore[arg-type]
    seen = teacher.new_page()
    seen.set_default_timeout(30_000)
    seen.goto("/sign-in")
    seen.locator("#sign-in-email").fill(TEACHER_EMAIL)
    seen.locator("#sign-in-password").fill(TEACHER_PASSWORD)
    seen.get_by_role("button", name="Sign in").click()
    expect(seen.locator(".alert--error")).to_be_visible()
    expect(seen.get_by_text("Alert")).to_be_visible()
    seen.get_by_role("link", name="4e B").click()
    expect(seen.locator(".alert--error")).to_be_visible()
    expect(seen.locator(".online").first).to_be_visible()
    seen.get_by_role("link", name="Julie M.", exact=True).click()
    expect(seen.get_by_text("Hello from Julie")).to_be_visible()
    seen.locator("a.contents__title").first.click()
    seen.get_by_role("button", name="Summarize").click()
    expect(seen.get_by_text(SUMMARY)).to_be_visible()
    teacher.close()

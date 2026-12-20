"""PAPER-145: the admin offers an example and features characters; a visitor chats."""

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
from livingpaper.application.totp import totp_code
from livingpaper.infrastructure.argon2_passwords import Argon2Passwords
from livingpaper.persistence.database import migrate
from livingpaper.web.app import create_app
from livingpaper.web.config import Settings
from tests.e2e.conftest import DESKTOP, EXAMPLES
from tests.e2e.fake_llm import REPLY, FakeLlm

ADMIN_EMAIL = "owner@example.com"
ADMIN_PASSWORD = "a-long-password"


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    fake = FakeLlm()
    yield fake
    fake.close()


@pytest.fixture
def platform_url(tmp_path: Path, llm: FakeLlm) -> Iterator[tuple[str, str]]:
    data = tmp_path / "data"
    app = create_app(Settings(data_directory=data, examples_directory=EXAMPLES, environment="production", mode="platform"))
    migrate(app.state.database)
    created = create_admin(app.state.admin_store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("The application did not start.")
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}", created.totp_secret
    server.should_exit = True
    thread.join(timeout=20)
    gc.collect()


@pytest.fixture
def platform_page(browser: Browser, platform_url: tuple[str, str]) -> Iterator[Page]:
    url, _ = platform_url
    context = browser.new_context(base_url=url, locale="en-US", **DESKTOP)
    opened = context.new_page()
    opened.set_default_timeout(30_000)
    yield opened
    context.close()


def test_the_admin_offers_an_example_and_a_visitor_chats(
    platform_page: Page, platform_url: tuple[str, str], llm: FakeLlm
) -> None:
    _, secret = platform_url
    platform_page.goto("/sign-in")
    platform_page.locator("#sign-in-email").fill(ADMIN_EMAIL)
    platform_page.locator("#sign-in-password").fill(ADMIN_PASSWORD)
    platform_page.locator("#sign-in-code").fill(totp_code(secret))
    platform_page.get_by_role("button", name="Sign in").click()

    platform_page.goto("/settings?add=other")
    platform_page.locator("#add-name").fill("Fake provider")
    platform_page.locator("#add-url").fill(llm.base_url)
    platform_page.locator("#add-key").fill("test-key-not-a-secret")
    platform_page.get_by_role("button", name="Connect and see the models").click()
    platform_page.get_by_role("button", name="Keep fake-model").click()
    expect(platform_page.get_by_text("fake-model was kept.")).to_be_visible()

    platform_page.goto("/admin")
    expect(platform_page.get_by_text("public-domain", exact=False)).to_be_visible()
    platform_page.locator("#public-model").select_option(label="fake-model")
    platform_page.get_by_role("button", name="Save the models").click()
    platform_page.get_by_role("button", name="Offer Le Malade imaginaire to the public").click()
    platform_page.locator("#featured-1").select_option(index=1)
    platform_page.locator("#featured-2").select_option(index=2)
    platform_page.locator("#featured-3").select_option(index=3)
    platform_page.get_by_role("button", name="Save the featured characters").click()

    platform_page.get_by_role("button", name="Sign out").click()
    platform_page.goto("/")
    expect(platform_page.locator("h1")).not_to_have_text("My library")
    expect(platform_page.get_by_role("link", name="Sign in").first).to_be_visible()
    platform_page.get_by_role("link", name=re.compile(r"^Chat with ")).first.click()
    expect(platform_page.locator("#chat-message")).to_be_visible()
    platform_page.locator("#chat-message").fill("Hello")
    platform_page.get_by_role("button", name="Send").click()
    expect(platform_page.get_by_text(REPLY)).to_be_visible()

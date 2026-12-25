"""PAPER-145: the admin offers an example and features characters; a visitor chats."""

import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, expect

from livingpaper.application.admin_account import create_admin
from livingpaper.application.totp import STEP_SECONDS, totp_code
from livingpaper.infrastructure.argon2_passwords import Argon2Passwords
from livingpaper.persistence.database import migrate
from livingpaper.web.app import create_app
from livingpaper.web.config import Settings
from tests.e2e.conftest import DESKTOP, EXAMPLES, PHONE, start_uvicorn, stop_uvicorn
from tests.e2e.fake_llm import REPLY, FakeLlm

ADMIN_EMAIL = "owner@example.com"
ADMIN_PASSWORD = "a-long-password"
_last_totp_step: dict[str, int] = {}


def _unused_totp_code(secret: str) -> str:
    """A TOTP code the admin sign-in has not used yet: a used code is refused."""
    now = datetime.now(UTC)
    current = int(now.timestamp()) // STEP_SECONDS
    last = _last_totp_step.get(secret)
    step = current if last is None or current > last else last + 1
    if step > current + 1:
        raise RuntimeError("No unused TOTP code is valid yet.")
    _last_totp_step[secret] = step
    return totp_code(secret, datetime.fromtimestamp(step * STEP_SECONDS, UTC))


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    fake = FakeLlm()
    yield fake
    fake.close()


@pytest.fixture
def platform_url(tmp_path: Path, llm: FakeLlm) -> Iterator[tuple[str, str]]:
    data = tmp_path / "data"
    app = create_app(Settings(data_directory=data, examples_directory=EXAMPLES, environment="production", mode="platform"))
    from tests.moderation_fakes import AllowingModerator

    app.state.moderator = AllowingModerator()
    migrate(app.state.database)
    created = create_admin(app.state.admin_store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)
    server, thread, url = start_uvicorn(app)
    yield url, created.totp_secret
    stop_uvicorn(server, thread, app)


def _sign_in_admin(page: Page, secret: str) -> None:
    page.goto("/sign-in")
    page.locator("#sign-in-email").fill(ADMIN_EMAIL)
    page.locator("#sign-in-password").fill(ADMIN_PASSWORD)
    page.get_by_role("button", name="Sign in").click()
    page.locator("#sign-in-code").fill(_unused_totp_code(secret))
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("button", name="Sign out")).to_be_visible()


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
def test_the_admin_offers_an_example_and_a_visitor_chats_until_the_budget(
    browser: Browser, platform_url: tuple[str, str], llm: FakeLlm, viewport: dict[str, Any]
) -> None:
    url, secret = platform_url
    context = browser.new_context(base_url=url, locale="en-US", **viewport)
    page = context.new_page()
    page.set_default_timeout(30_000)
    try:
        _sign_in_admin(page, secret)

        page.goto("/settings?add=other")
        page.locator("#add-name").fill("Fake provider")
        page.locator("#add-url").fill(llm.base_url)
        page.locator("#add-key").fill("test-key-not-a-secret")
        page.get_by_role("button", name="Connect and see the models").click()
        page.get_by_role("button", name="Keep fake-model").click()
        expect(page.get_by_text("fake-model was kept.")).to_be_visible()

        page.goto("/admin/offer")
        expect(page.get_by_text("public-domain", exact=False)).to_be_visible()
        page.locator("#public-model").select_option(label="fake-model")
        page.get_by_role("button", name="Save the models").click()
        page.get_by_role("button", name="Offer Le Malade imaginaire to the public").click()
        page.locator("#featured-1").select_option(index=1)
        page.locator("#featured-2").select_option(index=2)
        page.locator("#featured-3").select_option(index=3)
        page.get_by_role("button", name="Save the featured characters").click()

        page.get_by_role("button", name="Sign out").click()
        page.goto("/")
        expect(page.locator("h1")).to_have_text("Chat with the characters of great books")
        expect(page.locator(".invite")).to_have_count(3)
        expect(page.get_by_role("link", name="Sign in").first).to_be_visible()
        page.get_by_role("link", name=re.compile(r"^Write something else to ")).first.click()
        expect(page.locator("#chat-message")).to_be_visible()
        page.locator("#chat-message").fill("Hello")
        page.get_by_role("button", name="Send").click()
        expect(page.get_by_text(REPLY)).to_be_visible()

        # PAPER-174: the question of a character starts the chat, once: a reload finds the conversation and sends nothing.
        page.goto("/")
        ask = page.locator(".invite__ask").first
        question = ask.locator("span").last.inner_text()
        ask.click()
        expect(page.locator(".message--user")).to_contain_text(question)
        expect(page.get_by_text(REPLY)).to_be_visible()
        expect(page).to_have_url(re.compile(r"/chat\?conversation=[0-9a-f]+$"))
        asked = llm.chat_requests
        page.reload()
        expect(page.locator(".message--user")).to_have_count(1)
        expect(page.locator(".message--character")).to_have_count(1)
        assert llm.chat_requests == asked

        _sign_in_admin(page, secret)
        page.goto("/admin/budgets")
        expect(page.locator("h1")).to_have_text("Budgets")
        page.locator("#visitor-budget").fill("0")
        page.get_by_role("button", name="Save the budgets").click()
        expect(page.locator("#visitor-budget")).to_have_value("0")
        page.get_by_role("button", name="Sign out").click()
        page.goto("/")
        page.get_by_role("link", name=re.compile(r"^Write something else to ")).first.click()
        page.locator("#chat-message").fill("Again")
        page.get_by_role("button", name="Send").click()
        expect(page.get_by_text("The characters are resting for today. Come back tomorrow.")).to_be_visible()
        # The site speaks, not the character: the message goes back to the field and nothing is left in the conversation.
        expect(page.get_by_text("Your message was not sent")).to_be_visible()
        expect(page.locator("#chat-message")).to_have_value("Again")
        expect(page.locator(".message")).to_have_count(0)
    finally:
        context.close()


class FakeTurnstile:
    async def verify(self, token: str, ip: str) -> bool:
        return token == "ok-token"


TURNSTILE_SCRIPT = """
(() => {
  const fill = () => {
    document.querySelectorAll(".cf-turnstile").forEach((box) => {
      if (box.querySelector('[name="cf-turnstile-response"]')) return;
      const field = document.createElement("input");
      field.type = "hidden";
      field.name = "cf-turnstile-response";
      field.value = "ok-token";
      box.appendChild(field);
    });
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fill);
  else fill();
})();
"""


@pytest.fixture
def turnstile_url(tmp_path: Path, llm: FakeLlm) -> Iterator[tuple[str, str]]:
    data = tmp_path / "data"
    app = create_app(
        Settings(
            data_directory=data,
            examples_directory=EXAMPLES,
            environment="production",
            mode="platform",
            turnstile_site_key="site",
            turnstile_secret_key="secret",
        )
    )
    migrate(app.state.database)
    created = create_admin(app.state.admin_store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)
    app.state.turnstile = FakeTurnstile()
    from tests.moderation_fakes import AllowingModerator

    app.state.moderator = AllowingModerator()
    server, thread, url = start_uvicorn(app)
    yield url, created.totp_secret
    stop_uvicorn(server, thread, app)


def test_a_visitor_chats_with_the_content_security_policy_on(
    browser: Browser, turnstile_url: tuple[str, str], llm: FakeLlm
) -> None:
    url, secret = turnstile_url
    context = browser.new_context(base_url=url, locale="en-US", **DESKTOP)
    page = context.new_page()
    page.set_default_timeout(30_000)
    page.route(
        "https://challenges.cloudflare.com/**",
        lambda route: route.fulfill(status=200, content_type="application/javascript", body=TURNSTILE_SCRIPT),
    )
    try:
        page.goto("/sign-in")
        page.locator("#sign-in-email").fill(ADMIN_EMAIL)
        page.locator("#sign-in-password").fill(ADMIN_PASSWORD)
        page.get_by_role("button", name="Sign in").click()
        page.locator("#sign-in-code").fill(_unused_totp_code(secret))
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("button", name="Sign out")).to_be_visible()

        page.goto("/settings?add=other")
        page.locator("#add-name").fill("Fake provider")
        page.locator("#add-url").fill(llm.base_url)
        page.locator("#add-key").fill("test-key-not-a-secret")
        page.get_by_role("button", name="Connect and see the models").click()
        page.get_by_role("button", name="Keep fake-model").click()
        expect(page.get_by_text("fake-model was kept.")).to_be_visible()

        page.goto("/admin/offer")
        expect(page.get_by_text("public-domain", exact=False)).to_be_visible()
        page.locator("#public-model").select_option(label="fake-model")
        page.get_by_role("button", name="Save the models").click()
        page.get_by_role("button", name="Offer Le Malade imaginaire to the public").click()
        page.locator("#featured-1").select_option(index=1)
        page.locator("#featured-2").select_option(index=2)
        page.locator("#featured-3").select_option(index=3)
        page.get_by_role("button", name="Save the featured characters").click()

        page.get_by_role("button", name="Sign out").click()
        home = page.goto("/")
        assert home is not None
        csp = home.headers.get("content-security-policy", "")
        assert {"https://challenges.cloudflare.com"} <= set(re.split(r"[\s;]+", csp))
        assert "unsafe-inline" not in csp
        page.get_by_role("link", name=re.compile(r"^Write something else to ")).first.click()
        expect(page.locator("#chat-message")).to_be_visible()
        page.locator("#chat-message").fill("Hello")
        page.get_by_role("button", name="Send").click()
        expect(page.get_by_text(REPLY)).to_be_visible()

        # PAPER-174: a question chosen on the home page waits in the field for the robot check, then goes by itself.
        page.unroute("https://challenges.cloudflare.com/**")
        page.route("https://challenges.cloudflare.com/**", lambda route: route.fulfill(status=200, body=""))
        page.goto("/")
        ask = page.locator(".invite__ask").first
        question = ask.locator("span").last.inner_text()
        ask.click()
        expect(page.locator("#chat-message")).to_have_value(question)
        expect(page.locator(".message")).to_have_count(0)
        page.evaluate(TURNSTILE_SCRIPT)
        expect(page.locator(".message--user")).to_contain_text(question)
        expect(page.get_by_text(REPLY)).to_be_visible()
        expect(page.locator("#chat-message")).to_have_value("")
    finally:
        context.close()

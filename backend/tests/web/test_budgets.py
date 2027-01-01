"""PAPER-147: cost of each visitor message, budgets, rate limit, Turnstile, IP hashes. Personal mode is unchanged."""

import asyncio
import contextlib
import json
import re
import threading
from collections.abc import AsyncIterator, Iterator, MutableMapping
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from starlette.requests import ClientDisconnect

from livingpaper.application.chat_models import ChatFailureKind, ChatMessage, ChatProviderError, UsageMeter
from livingpaper.domain.costs import tokens_from_letters
from livingpaper.domain.providers import KeptModel, LlmSettings, ModelKind, ProviderAccount
from livingpaper.infrastructure.langchain_models import LangChainChatModelFactory, close_http_clients
from livingpaper.web.csrf import HEADER_NAME
from livingpaper.web.visitor_id import COOKIE_NAME
from tests.chat_fakes import ChatModels
from tests.e2e.fake_llm import FIRST_PIECE, FakeLlm
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, sign_in, started, token_of
from tests.web.test_visitors import ACCOUNT, ADMIN_MODEL, PUBLIC_MODEL, example_ids, offer_examples, save_models

RESTING = "The characters are resting for today. Come back tomorrow."
RATE = "Too many messages for now. Please wait a little and try again."
TURNSTILE = "Please confirm you are not a robot, then send your message again."
BUSY = "A reply is already being written. Please wait until it is finished."


class FakeTurnstile:
    def __init__(self, accept: bool = True) -> None:
        self.accept = accept
        self.seen: list[str] = []

    async def verify(self, token: str, ip: str) -> bool:
        self.seen.append(token)
        return self.accept and token == "ok-token"


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def platform(make_app: AppFactory, clock: FrozenClock) -> Iterator[tuple[TestClient, FastAPI, str]]:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    app.state.budgets.clock = clock
    created = make_admin(app)
    save_models(app)
    ids = example_ids(app)
    offer_examples(app, ids[0], featured=[(ids[0], 1), (ids[0], 2), (ids[0], 3)])
    app.state.platform_offer.choose_public_model(PUBLIC_MODEL)
    app.state.chat_models = ChatModels("Hello", ", reader.")
    try:
        yield client, app, created.totp_secret
    finally:
        client.__exit__(None, None, None)


def chat_path(app: FastAPI) -> str:
    return f"/books/{example_ids(app)[0]}/characters/1/chat?handler=Message"


def post_chat(client: TestClient, app: FastAPI, text: str = "Hello", extra: dict[str, object] | None = None) -> Any:
    token = token_of(client, "/")
    body: dict[str, object] = {"messages": [{"role": "user", "content": text}]}
    if extra:
        body.update(extra)
    return client.post(
        chat_path(app),
        content=json.dumps(body).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    )


def cost_rows(app: FastAPI) -> list[tuple[object, ...]]:
    with app.state.database.connect() as connection:
        return [tuple(row) for row in connection.execute(text("SELECT * FROM cost_line"))]


def test_personal_mode_stores_no_cost_and_sets_no_visitor_cookie(make_app: AppFactory) -> None:
    app = make_app()
    with TestClient(app, follow_redirects=False) as client:
        save_models(app)
        app.state.chat_models = ChatModels("Hello")
        token = token_of(client, "/")
        book_id = example_ids(app)[0]
        answer = client.post(
            f"/books/{book_id}/characters/1/chat?handler=Message",
            content=json.dumps({"messages": [{"role": "user", "content": "Hello"}]}).encode(),
            headers={HEADER_NAME: token, "Content-Type": "application/json"},
        )
        rows = cost_rows(app)

    assert answer.status_code == 200
    assert COOKIE_NAME not in client.cookies
    assert rows == []


def test_a_visitor_message_stores_its_cost_without_the_text(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform

    answer = post_chat(client, app, "A secret sentence")
    rows = cost_rows(app)
    dumped = json.dumps([[str(cell) for cell in row] for row in rows])

    assert answer.status_code == 200
    assert "Hello" in answer.text
    assert rows
    assert "A secret sentence" not in dumped
    assert "Hello" not in dumped
    assert any(Decimal(str(row[10])) > 0 for row in rows)


def test_a_cut_reply_still_stores_the_tokens_spent(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    models = ChatModels("Hello", ", reader.")
    models.failure = ChatProviderError(ChatFailureKind.STREAM_CUT, "cut")
    models.cut_after = 1
    app.state.chat_models = models

    post_chat(client, app)
    rows = cost_rows(app)

    assert rows
    assert any(int(str(row[7])) > 0 or int(str(row[9])) > 0 for row in rows)


def test_when_the_visitor_budget_is_spent_the_chat_says_so_and_the_site_keeps_working(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, secret = platform
    budgets = app.state.budgets
    budgets.save_limits(site_per_day=Decimal("1"), visitor_per_day=Decimal("0.000001"), messages_per_hour=60)
    first = post_chat(client, app)
    second = post_chat(client, app, "Again")
    home = client.get("/")

    assert first.status_code == 200
    assert RESTING in second.text
    assert second.status_code == 200
    assert home.status_code == 200
    assert "error" not in text_of(second.text).lower() or RESTING in second.text
    _ = secret


def test_clearing_cookies_does_not_give_a_new_visitor_budget(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    app.state.budgets.save_limits(site_per_day=Decimal("1"), visitor_per_day=Decimal("0.000001"), messages_per_hour=60)
    post_chat(client, app)
    client.cookies.delete(COOKIE_NAME)
    client.cookies.delete("lp_csrf")

    again = post_chat(client, app, "New cookie")

    assert RESTING in again.text


def test_the_budget_resets_at_midnight_paris(platform: tuple[TestClient, FastAPI, str], clock: FrozenClock) -> None:
    client, app, _ = platform
    clock._now = clock.now().replace(hour=21, minute=0)
    app.state.budgets.save_limits(site_per_day=Decimal("1"), visitor_per_day=Decimal("0.000001"), messages_per_hour=60)
    post_chat(client, app)
    refused = post_chat(client, app, "Still today")
    clock.advance(hours=2)
    later = post_chat(client, app, "Tomorrow")

    assert RESTING in refused.text
    assert RESTING not in later.text
    assert "Hello" in later.text


def test_the_sixty_first_message_gets_a_calm_rate_limit_message(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    app.state.budgets.save_limits(site_per_day=Decimal("100"), visitor_per_day=Decimal("100"), messages_per_hour=2)
    post_first = post_chat(client, app, "One").text
    post_chat(client, app, "Two")
    third = post_chat(client, app, "Three")

    assert third.status_code == 200
    assert RATE in third.text
    # The page then knows that the site speaks, not the character.
    assert '"calm"' in third.text
    assert '"calm"' not in post_first


def test_without_turnstile_keys_the_first_message_needs_no_token(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform

    answer = post_chat(client, app)

    assert answer.status_code == 200
    assert "Hello" in answer.text


def test_with_turnstile_keys_the_first_message_without_a_valid_token_is_refused(make_app: AppFactory, clock: FrozenClock) -> None:
    app = platform_app(make_app, turnstile_site_key="site", turnstile_secret_key="secret")
    client = started(app)
    app.state.clock = clock
    app.state.budgets.clock = clock
    make_admin(app)
    save_models(app)
    ids = example_ids(app)
    offer_examples(app, ids[0], featured=[(ids[0], 1), (ids[0], 2), (ids[0], 3)])
    app.state.platform_offer.choose_public_model(PUBLIC_MODEL)
    app.state.chat_models = ChatModels("Hello")
    fake = FakeTurnstile(accept=True)
    app.state.turnstile = fake
    try:
        refused = post_chat(client, app)
        accepted = post_chat(client, app, extra={"turnstileToken": "ok-token"})
        page = client.get(f"/books/{ids[0]}/characters/1/chat")
        headers = client.get("/").headers
    finally:
        client.__exit__(None, None, None)

    assert TURNSTILE in refused.text
    assert "Hello" in accepted.text
    assert fake.seen == ["ok-token"]
    assert "https://challenges.cloudflare.com/turnstile/v0/api.js" in re.findall(r'<script src="([^"]+)"', page.text)
    csp = headers.get("content-security-policy", "")
    assert {"https://challenges.cloudflare.com"} <= set(re.split(r"[\s;]+", csp))
    assert "unsafe-inline" not in csp


def test_without_turnstile_the_security_headers_do_not_name_cloudflare(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, _, _ = platform
    headers = client.get("/").headers

    assert "challenges.cloudflare.com" not in headers.get("content-security-policy", "")
    assert "challenges.cloudflare.com" not in str(headers)


def test_an_ip_is_stored_only_as_an_hmac_and_deleted_after_thirty_days(
    platform: tuple[TestClient, FastAPI, str], clock: FrozenClock
) -> None:
    client, app, _ = platform
    post_chat(client, app)
    with app.state.database.connect() as connection:
        hashes = [row[0] for row in connection.execute(text("SELECT ip_hash FROM ip_seen"))]
        raw = [tuple(row) for row in connection.execute(text("SELECT * FROM ip_seen"))]
    dumped = json.dumps([[str(cell) for cell in row] for row in raw])

    clock.advance(days=31)
    app.state.budgets.forget_old_ips()
    with app.state.database.connect() as connection:
        left = list(connection.execute(text("SELECT ip_hash FROM ip_seen")))

    assert hashes
    assert all(len(item) == 64 for item in hashes)
    assert "testclient" not in dumped
    assert left == []


class SilentUsage(ChatModels):
    """A provider that reaches the model and never reports tokens."""

    async def stream(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> AsyncIterator[str]:
        self.streamed.append(messages)
        written: list[str] = []
        try:
            for piece in self.pieces:
                written.append(piece)
                yield piece
        finally:
            if usage is not None:
                letters = sum(len(message.content) for message in messages)
                usage.add(tokens_from_letters(letters), 0, tokens_from_letters(len("".join(written))))


class SlowReply(ChatModels):
    def __init__(self) -> None:
        super().__init__("Hello", ", reader.")
        self.started = threading.Event()
        self.release = threading.Event()

    async def stream(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> AsyncIterator[str]:
        self.started.set()
        await asyncio.to_thread(self.release.wait, 10)
        async for piece in super().stream(messages, usage):
            yield piece


def test_a_reply_without_reported_tokens_still_stores_an_estimate(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    app.state.chat_models = SilentUsage("Hello", ", reader.")

    post_chat(client, app, "Hello there")
    rows = cost_rows(app)

    assert rows
    assert any(int(str(row[7])) > 0 or int(str(row[9])) > 0 for row in rows)
    assert any(Decimal(str(row[10])) > 0 for row in rows)


def test_an_aborted_stream_still_stores_an_estimate(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    models = SilentUsage("Hello", ", reader.")
    app.state.chat_models = models
    token = token_of(client, "/")
    with client.stream(
        "POST",
        chat_path(app),
        content=json.dumps({"messages": [{"role": "user", "content": "Hello there"}]}).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    ) as answer:
        next(answer.iter_lines())
    rows = cost_rows(app)

    assert rows
    assert any(int(str(row[7])) > 0 or int(str(row[9])) > 0 for row in rows)


def test_a_stream_that_never_starts_releases_the_reply_slot(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    token = token_of(client, "/")
    book_id = example_ids(app)[0]
    cookies = "; ".join(f"{name}={value}" for name, value in client.cookies.items())

    async def abandon() -> None:
        body = json.dumps({"messages": [{"role": "user", "content": "Hello"}]}).encode()
        path = f"/books/{book_id}/characters/1/chat"
        scope: dict[str, object] = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"handler=Message",
            "headers": [
                (b"host", b"testserver"),
                (b"content-type", b"application/json"),
                (HEADER_NAME.lower().encode(), token.encode()),
                (b"cookie", cookies.encode()),
            ],
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
            "app": app,
        }
        received = False

        async def receive() -> dict[str, object]:
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message: MutableMapping[str, Any]) -> None:
            if message["type"] == "http.response.start":
                raise OSError("The visitor left before the reply started.")

        with contextlib.suppress(OSError, ClientDisconnect):
            await app(scope, receive, send)

    asyncio.run(abandon())
    again = post_chat(client, app, "Again")

    assert BUSY not in again.text
    assert "Hello" in again.text


def test_a_second_reply_for_the_same_visitor_waits_with_a_calm_message(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    slow = SlowReply()
    app.state.chat_models = slow
    first: list[Any] = []

    def send() -> None:
        first.append(post_chat(client, app, "One"))

    worker = threading.Thread(target=send)
    worker.start()
    assert slow.started.wait(timeout=5)
    second = post_chat(client, app, "Two")
    slow.release.set()
    worker.join(timeout=10)
    third = post_chat(client, app, "Three")

    assert BUSY in second.text
    assert first and "Hello" in first[0].text
    assert "Hello" in third.text


def test_rate_hits_older_than_one_hour_are_deleted_when_the_visitor_writes_again(
    platform: tuple[TestClient, FastAPI, str], clock: FrozenClock
) -> None:
    client, app, _ = platform
    post_chat(client, app)
    clock.advance(hours=2)
    post_chat(client, app, "Later")
    with app.state.database.connect() as connection:
        hits = list(connection.execute(text("SELECT at FROM rate_hit")))

    assert len(hits) == 1


def test_the_admin_edits_budgets_prices_and_sees_spending(platform: tuple[TestClient, FastAPI, str], clock: FrozenClock) -> None:
    client, app, secret = platform
    post_chat(client, app)
    assert sign_in(client, secret, clock).status_code == 302
    token = token_of(client, "/admin/budgets")

    budgets_page = client.get("/admin/budgets")
    saved = client.post(
        "/admin/budgets?handler=Limits",
        data={
            "__RequestVerificationToken": token,
            "site": "2.5",
            "visitor": "0.1",
            "rate": "30",
        },
    )
    prices = client.post(
        "/admin/budgets?handler=Prices",
        data={
            "__RequestVerificationToken": token,
            "model": PUBLIC_MODEL,
            "input": "1.5",
            "output": "3",
        },
    )
    spending = client.get("/admin/spending")
    limits = app.state.budgets.limits()
    kept = app.state.llm_settings.repository.load().find_model(PUBLIC_MODEL)

    assert budgets_page.status_code == 200
    assert 'id="site-budget"' in budgets_page.text and 'value="1"' in budgets_page.text
    assert 'id="visitor-budget"' in budgets_page.text and 'value="0.05"' in budgets_page.text
    assert 'id="rate-limit"' in budgets_page.text and 'value="60"' in budgets_page.text
    assert saved.status_code == 302
    assert prices.status_code == 302
    assert limits.site_per_day == Decimal("2.5")
    assert limits.visitor_per_day == Decimal("0.1")
    assert limits.messages_per_hour == 30
    assert kept is not None and kept.input_price == Decimal("1.5") and kept.output_price == Decimal("3")
    assert spending.status_code == 200
    assert "Today" in text_of(spending.text) or "today" in text_of(spending.text).lower()


def test_a_model_without_a_price_cannot_be_chosen_for_the_public(
    platform: tuple[TestClient, FastAPI, str], clock: FrozenClock
) -> None:
    client, app, secret = platform
    settings = LlmSettings()
    settings.add_account(ProviderAccount(ACCOUNT, "Fake", "http://127.0.0.1:9/v1", "test-key"))
    settings.keep(KeptModel(PUBLIC_MODEL, ACCOUNT, "public-model", kind=ModelKind.CHAT, context=100_000), fill=False)
    settings.keep(
        KeptModel(
            ADMIN_MODEL,
            ACCOUNT,
            "admin-model",
            kind=ModelKind.CHAT,
            context=100_000,
            input_price=Decimal("0.15"),
            output_price=Decimal("0.15"),
        ),
        fill=False,
    )
    app.state.llm_settings.repository.save(settings)
    app.state.platform_offer.forget_missing_models()
    assert sign_in(client, secret, clock).status_code == 302
    token = token_of(client, "/admin")

    refused = client.post(
        "/admin/offer?handler=Models",
        data={"__RequestVerificationToken": token, "publicModel": PUBLIC_MODEL, "classModel": ""},
    )
    refused_class = client.post(
        "/admin/offer?handler=Models",
        data={"__RequestVerificationToken": token, "publicModel": ADMIN_MODEL, "classModel": PUBLIC_MODEL},
    )

    assert refused.status_code == 200
    assert app.state.platform_offer.current().public_model_id != PUBLIC_MODEL
    assert refused_class.status_code == 200
    assert app.state.platform_offer.current().class_model_id != PUBLIC_MODEL
    _ = ADMIN_MODEL


def test_a_visitor_never_opens_the_budget_pages(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, _, _ = platform

    assert client.get("/admin/budgets").status_code in {302, 403, 404}
    assert client.get("/admin/spending").status_code in {302, 403, 404}


def test_a_visitor_who_leaves_in_the_middle_of_a_reply_still_pays_for_the_whole_prompt(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    """Closing the page before the end is not a way to chat for free: the provider bills the prompt (profile, story) anyway."""
    client, app, _ = platform
    llm = FakeLlm()
    llm.hold_the_chat_after_the_first_piece()
    settings = app.state.llm_settings.repository.load()
    settings.accounts[0] = replace(settings.accounts[0], base_url=llm.base_url)
    app.state.llm_settings.repository.save(settings)
    app.state.chat_models = LangChainChatModelFactory()
    token = token_of(client, "/")
    headers = [
        (b"host", b"testserver"),
        (b"content-type", b"application/json"),
        (HEADER_NAME.lower().encode(), token.encode()),
        (b"cookie", "; ".join(f"{name}={value}" for name, value in client.cookies.items()).encode()),
    ]

    async def leave_after_the_first_piece() -> None:
        # As uvicorn: version 2.3, where Starlette cancels the reply when the browser leaves.
        scope: dict[str, object] = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": chat_path(app).split("?")[0],
            "raw_path": chat_path(app).split("?")[0].encode(),
            "query_string": b"handler=Message",
            "headers": headers,
            "client": ("testclient", 50000),
            "server": ("testserver", 80),
            "app": app,
        }
        sent = [{"type": "http.request", "body": b'{"messages":[{"role":"user","content":"Hello"}]}', "more_body": False}]
        first_piece = asyncio.Event()

        async def receive() -> dict[str, object]:
            if sent:
                return sent.pop()
            await first_piece.wait()
            return {"type": "http.disconnect"}

        async def send(message: MutableMapping[str, Any]) -> None:
            if FIRST_PIECE.encode() in message.get("body", b""):
                first_piece.set()

        try:
            await asyncio.wait_for(app(scope, receive, send), timeout=20)
        finally:
            await close_http_clients()

    try:
        asyncio.run(leave_after_the_first_piece())
        rows = cost_rows(app)
        prompt_letters = sum(len(message["content"]) for message in json.loads(llm.last_chat_body())["messages"])
    finally:
        llm.close()

    assert sum(int(str(row[7])) for row in rows) >= tokens_from_letters(prompt_letters)
    stored = app.state.conversations.list_newest()[0]
    assert [message.content for message in stored.messages] == ["Hello", FIRST_PIECE.strip()]
    assert not app.state.budgets._in_flight_visitors

"""PAPER-146: in platform mode visitor conversations are stored, shown to the admin, and never mixed between visitors.
Personal mode stores nothing. Logs never hold a message."""

import json
import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.application.chat_models import ChatFailureKind, ChatMessage, ChatProviderError
from livingpaper.application.conversation import check_conversation
from livingpaper.application.conversations import StoredConversation
from livingpaper.web.csrf import HEADER_NAME
from livingpaper.web.visitor_id import COOKIE_NAME
from tests.analysis_fakes import ChosenModel, KeyedPrompts
from tests.chat_fakes import ChatModels
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import add_books, text_of
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, sign_in, started, token_of
from tests.web.test_visitors import PUBLIC_MODEL, example_ids, offer_examples, save_models

SECRET_MESSAGE = "the-secret-visitor-sentence-xyz"


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def platform(make_app: AppFactory, clock: FrozenClock) -> Iterator[tuple[TestClient, FastAPI, str]]:
    app = platform_app(make_app)
    client = started(app)
    app.state.clock = clock
    created = make_admin(app)
    save_models(app)
    app.state.chat_models = ChatModels("Hello", ", reader.")
    try:
        yield client, app, created.totp_secret
    finally:
        client.__exit__(None, None, None)


def prepare(app: FastAPI) -> str:
    ids = example_ids(app)
    offer_examples(app, ids[0], featured=[(ids[0], 1), (ids[0], 2), (ids[0], 3)])
    app.state.platform_offer.choose_public_model(PUBLIC_MODEL)
    return ids[0]


def send(
    client: TestClient,
    book_id: str,
    text: str,
    conversation_id: str | None = None,
    history: list[dict[str, str]] | None = None,
) -> tuple[int, list[dict[str, str]]]:
    token = token_of(client, "/")
    messages = history or []
    messages = [*messages, {"role": "user", "content": text}]
    body: dict[str, object] = {"messages": messages}
    if conversation_id is not None:
        body["conversationId"] = conversation_id
    answer = client.post(
        f"/books/{book_id}/characters/1/chat?handler=Message",
        content=json.dumps(body).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    )
    lines = [json.loads(line) for line in answer.text.splitlines() if line.strip()] if answer.status_code == 200 else []
    return answer.status_code, lines


def conversation_id_of(lines: list[dict[str, str]]) -> str:
    found = [line["id"] for line in lines if line.get("type") == "conversation"]
    assert found, lines
    return found[0]


def stored(app: FastAPI) -> list[StoredConversation]:
    return list(app.state.conversations.list_newest())


def test_a_visitor_message_and_reply_are_stored_with_visitor_book_character_and_dates(
    platform: tuple[TestClient, FastAPI, str], clock: FrozenClock
) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    client.get("/")
    visitor = client.cookies.get(COOKIE_NAME)

    status, lines = send(client, book_id, SECRET_MESSAGE)
    saved = stored(app)

    assert status == 200
    assert len(saved) == 1
    conversation = saved[0]
    assert conversation.visitor_id == visitor
    assert conversation.book_id == book_id and conversation.character_position == 1
    assert conversation.created_at == clock.now() and conversation.updated_at == clock.now()
    assert [message.role for message in conversation.messages] == ["user", "assistant"]
    assert conversation.messages[0].content == SECRET_MESSAGE
    assert conversation.messages[1].content == "Hello, reader."
    assert conversation_id_of(lines) == conversation.id


def test_the_public_chat_says_conversations_are_kept_and_may_be_read_by_the_admin(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    book_id = prepare(app)

    page = text_of(client.get(f"/books/{book_id}/characters/1/chat").text)

    assert "kept" in page.lower() or "stored" in page.lower()
    assert "admin" in page.lower()
    assert "not saved" not in page.lower()


def test_the_public_chat_in_french_says_the_same(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    token = token_of(client, "/")
    client.post("/language", data={"code": "fr", "returnUrl": "/", "__RequestVerificationToken": token})

    page = text_of(client.get(f"/books/{book_id}/characters/1/chat").text)

    assert "conserv" in page.lower()
    assert "admin" in page.lower() or "administrateur" in page.lower()


def test_personal_mode_stores_nothing_and_still_says_the_conversation_is_not_saved(
    make_app: AppFactory,
) -> None:
    from tests.samples import complete_book

    app = make_app()
    book = complete_book()
    add_books(app, book)
    app.state.chat_models = ChatModels()
    app.state.model_choices = type("Choices", (), {"chat_available": lambda self: True, "analysis_enabled": lambda self: True})()
    app.state.llm_settings = ChosenModel()
    app.state.prompts = KeyedPrompts()
    with TestClient(app, follow_redirects=False) as client:
        page = client.get(f"/books/{book.id}/characters/1/chat")
        token = token_of(client, "/")
        answer = client.post(
            f"/books/{book.id}/characters/1/chat?handler=Message",
            content=json.dumps({"messages": [{"role": "user", "content": SECRET_MESSAGE}]}).encode(),
            headers={HEADER_NAME: token, "Content-Type": "application/json"},
        )
        saved = stored(app)

    assert page.status_code == 200
    assert "not saved" in text_of(page.text).lower()
    assert answer.status_code == 200
    assert saved == []
    assert COOKIE_NAME not in (page.headers.get("set-cookie") or "")


def test_logs_never_contain_a_message(platform: tuple[TestClient, FastAPI, str], caplog: pytest.LogCaptureFixture) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    caplog.set_level(logging.DEBUG)

    send(client, book_id, SECRET_MESSAGE)

    assert SECRET_MESSAGE not in caplog.text
    assert "Hello, reader." not in caplog.text


def test_the_admin_lists_conversations_newest_first_and_reads_one_in_full(
    platform: tuple[TestClient, FastAPI, str], clock: FrozenClock
) -> None:
    client, app, secret = platform
    book_id = prepare(app)
    send(client, book_id, "First talk")
    clock.advance(hours=1)
    send(client, book_id, "Second talk")
    listed = stored(app)
    newest, oldest = listed[0], listed[1]

    assert sign_in(client, secret, clock).status_code == 302
    index = client.get("/admin/conversations")
    detail = client.get(f"/admin/conversations/{newest.id}")
    text = text_of(index.text)

    assert index.status_code == 200
    assert newest.book_title in text
    assert newest.character_name in text
    assert index.text.index(f"/admin/conversations/{newest.id}") < index.text.index(f"/admin/conversations/{oldest.id}")
    assert detail.status_code == 200
    full = text_of(detail.text)
    assert "Second talk" in full
    assert "Hello, reader." in full


def test_nobody_else_reaches_the_admin_conversation_pages(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    send(client, book_id, "Hello")
    conversation = stored(app)[0]
    token = token_of(client, "/")

    pages = [
        client.get("/admin/conversations"),
        client.get(f"/admin/conversations/{conversation.id}"),
        client.post(f"/admin/conversations/{conversation.id}?handler=Delete", data={"__RequestVerificationToken": token}),
    ]

    assert pages[0].status_code == 302 and "/sign-in" in pages[0].headers.get("location", "")
    assert pages[1].status_code == 302
    assert pages[2].status_code == 403
    assert stored(app)


def test_the_admin_can_delete_a_conversation(platform: tuple[TestClient, FastAPI, str], clock: FrozenClock) -> None:
    client, app, secret = platform
    book_id = prepare(app)
    send(client, book_id, "Hello")
    conversation = stored(app)[0]
    assert sign_in(client, secret, clock).status_code == 302
    token = token_of(client, "/admin/conversations")

    gone = client.post(
        f"/admin/conversations/{conversation.id}?handler=Delete",
        data={"__RequestVerificationToken": token},
    )

    assert gone.status_code == 302
    assert stored(app) == []
    assert client.get(f"/admin/conversations/{conversation.id}").status_code == 404


def test_the_owner_reopens_and_continues_a_stored_conversation(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    _, first = send(client, book_id, "Hello")
    conversation_id = conversation_id_of(first)

    page = client.get(f"/books/{book_id}/characters/1/chat?conversation={conversation_id}")
    status, _ = send(
        client,
        book_id,
        "And then?",
        conversation_id=conversation_id,
        history=[{"role": "user", "content": "Hello"}, {"role": "assistant", "content": "Hello, reader."}],
    )
    conversation = app.state.conversations.get(conversation_id)

    assert page.status_code == 200
    assert "Hello" in page.text and "Hello, reader." in page.text
    assert status == 200
    assert conversation is not None
    assert [message.content for message in conversation.messages] == [
        "Hello",
        "Hello, reader.",
        "And then?",
        "Hello, reader.",
    ]


def test_a_visitor_cannot_read_or_write_another_visitors_conversation_by_sending_its_id(
    platform: tuple[TestClient, FastAPI, str], make_app: AppFactory
) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    _, first = send(client, book_id, "Private words")
    conversation_id = conversation_id_of(first)

    other = started(app)
    try:
        other.get("/")
        stolen_page = other.get(f"/books/{book_id}/characters/1/chat?conversation={conversation_id}")
        stolen_write, _ = send(other, book_id, "I am someone else", conversation_id=conversation_id)
        conversation = app.state.conversations.get(conversation_id)
    finally:
        other.__exit__(None, None, None)

    assert stolen_page.status_code == 404
    assert stolen_write in {403, 404}
    assert conversation is not None
    assert [message.content for message in conversation.messages] == ["Private words", "Hello, reader."]
    assert "Private words" not in stolen_page.text


def test_personal_mode_has_no_admin_conversation_page(client: TestClient) -> None:
    assert client.get("/admin/conversations").status_code == 404


class WatchingModels(ChatModels):
    def __init__(self, app: FastAPI) -> None:
        super().__init__("Hello", ", reader.")
        self.app = app
        self.stored_before_call: list[tuple[str, str]] = []

    async def stream(self, messages: list[ChatMessage], usage: object = None):  # type: ignore[no-untyped-def]
        saved = stored(self.app)
        if saved:
            self.stored_before_call = [(message.role, message.content) for message in saved[0].messages]
        async for piece in ChatModels.stream(self, messages, usage):  # type: ignore[arg-type]
            yield piece


def test_a_visitor_message_is_stored_before_the_model_is_called(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    models = WatchingModels(app)
    app.state.chat_models = models

    send(client, book_id, SECRET_MESSAGE)

    assert models.stored_before_call == [("user", SECRET_MESSAGE)]


def test_a_failed_reply_still_stores_the_visitor_message(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    models = ChatModels("Hello", ", reader.")
    models.failure = RuntimeError("secret detail")
    app.state.chat_models = models

    status, lines = send(client, book_id, SECRET_MESSAGE)
    saved = stored(app)

    assert status == 200
    assert lines[-1]["type"] == "error"
    assert len(saved) == 1
    assert [(message.role, message.content) for message in saved[0].messages] == [("user", SECRET_MESSAGE)]


def test_a_cut_reply_stores_the_visitor_message_and_the_partial_reply(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    models = ChatModels("Hello", ", reader.")
    models.failure, models.cut_after = ChatProviderError(ChatFailureKind.STREAM_CUT, "cut"), 1
    app.state.chat_models = models

    status, lines = send(client, book_id, SECRET_MESSAGE)
    saved = stored(app)

    assert status == 200
    assert {"type": "text", "text": "Hello"} in lines
    assert len(saved) == 1
    assert [(message.role, message.content) for message in saved[0].messages] == [
        ("user", SECRET_MESSAGE),
        ("assistant", "Hello"),
    ]


def test_after_a_failed_reply_the_next_message_sends_a_valid_history_to_the_model(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    failing = ChatModels("Hello", ", reader.")
    failing.failure = RuntimeError("down")
    app.state.chat_models = failing
    _, first = send(client, book_id, "Hello")
    conversation_id = conversation_id_of(first)

    models = ChatModels("Hello", ", reader.")
    app.state.chat_models = models
    status, _ = send(client, book_id, "Hello", conversation_id=conversation_id)
    history = models.streamed[0][1:]
    saved = app.state.conversations.get(conversation_id)

    assert status == 200
    assert check_conversation(history) is None
    assert [message.content for message in history] == ["Hello"]
    assert saved is not None
    assert [message.content for message in saved.messages] == ["Hello", "Hello, reader."]


def test_closing_the_stream_still_stores_the_visitor_message_and_any_partial_reply(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    book_id = prepare(app)
    token = token_of(client, "/")
    with client.stream(
        "POST",
        f"/books/{book_id}/characters/1/chat?handler=Message",
        content=json.dumps({"messages": [{"role": "user", "content": SECRET_MESSAGE}]}).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    ) as answer:
        next(answer.iter_lines())
    saved = stored(app)

    assert saved
    assert saved[0].messages[0].role == "user"
    assert saved[0].messages[0].content == SECRET_MESSAGE
    if len(saved[0].messages) > 1:
        assert saved[0].messages[1].role == "assistant"
        assert saved[0].messages[1].content

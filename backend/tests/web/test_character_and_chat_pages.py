"""The sheet of a character and the chat (the .NET CharacterPageTests and ChatPageTests), with a fake chat model: the reply streams
as NDJSON; a conversation that cannot be answered is refused; a failure is a code the page turns into words."""

import json
from dataclasses import replace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.application.chat_models import ChatFailureKind, ChatProviderError
from livingpaper.domain.book import Book
from livingpaper.domain.scenery import CharacterWords, default_scenery
from tests.analysis_fakes import ChosenModel, KeyedPrompts
from tests.chat_fakes import ChatModels
from tests.samples import complete_book, new_book
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import add_books, text_of

TOKEN_FIELD = "__RequestVerificationToken"


class Choices:
    def __init__(self, chat: bool) -> None:
        self.chat = chat

    def analysis_enabled(self) -> bool:
        return True

    def chat_available(self) -> bool:
        return self.chat


class Site:
    def __init__(self, make_app: AppFactory, *books: Book, chat: bool = True) -> None:
        self.app: FastAPI = make_app()
        add_books(self.app, *books)
        self.models = ChatModels()
        self.app.state.model_choices = Choices(chat)
        self.app.state.llm_settings = ChosenModel()
        self.app.state.chat_models = self.models
        self.app.state.prompts = KeyedPrompts()
        self.client = TestClient(self.app, follow_redirects=False)
        page = self.client.get("/").text
        start = page.index(f'name="{TOKEN_FIELD}" value="') + len(f'name="{TOKEN_FIELD}" value="')
        self.token = page[start : page.index('"', start)]

    def send(self, book: Book, body: object, position: int = 1, raw: bytes | None = None) -> tuple[int, list[dict[str, str]]]:
        answer = self.client.post(
            f"/books/{book.id}/characters/{position}/chat?handler=Message",
            content=raw if raw is not None else json.dumps(body).encode(),
            headers={"RequestVerificationToken": self.token, "Content-Type": "application/json"},
        )
        lines = [json.loads(line) for line in answer.text.splitlines() if line.strip()] if answer.status_code == 200 else []
        return answer.status_code, lines


def messages(*texts: str) -> dict[str, object]:
    return {"messages": [{"role": "user" if i % 2 == 0 else "assistant", "content": t} for i, t in enumerate(texts)]}


def test_the_sheet_shows_the_profile_in_paragraphs_and_offers_the_chat(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)

    page = site.client.get(f"/books/{book.id}/characters/1").text

    assert "<title>Argan</title>" in page and 'class="dropcap"' in page and "I am Argan, and I am ill." in page
    assert page.count(f'href="/books/{book.id}/characters/1/chat"') == 2
    assert 'name="chatProfile"' in page


def test_without_a_model_to_chat_the_sheet_says_why(make_app: AppFactory) -> None:
    book = complete_book()

    page = Site(make_app, book, chat=False).client.get(f"/books/{book.id}/characters/1").text

    assert "/chat" not in page and "Chat is off" in page


def test_a_character_that_does_not_exist_or_a_book_not_done_is_not_found(make_app: AppFactory) -> None:
    book, waiting = complete_book(), new_book()
    waiting.title = "Waiting"
    site = Site(make_app, book, waiting)

    assert site.client.get(f"/books/{book.id}/characters/9").status_code == 404
    assert site.client.get(f"/books/{book.id}/characters/x").status_code == 404
    assert site.client.get(f"/books/{waiting.id}/characters/1/chat").status_code == 404


def test_a_sheet_saved_says_so_and_the_chat_uses_it(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)

    answer = site.client.post(
        f"/books/{book.id}/characters/1",
        data={
            "name": " Argan ",
            "shortDescription": "A rich man.",
            "chatProfile": "I am Argan.\r\n\r\nI fear doctors.",
            TOKEN_FIELD: site.token,
        },
    )

    assert answer.status_code == 302 and answer.headers["location"] == f"/books/{book.id}/characters/1"
    page = site.client.get(f"/books/{book.id}/characters/1").text
    assert "Argan" in page and "<p>I fear doctors.</p>" in page and "was saved" in text_of(page)
    site.send(book, messages("Hello"))
    assert "profile=I am Argan.\n\nI fear doctors." in site.models.system()


def test_a_sheet_refused_shows_what_was_typed_and_the_errors_beside_their_fields(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)

    page = site.client.post(
        f"/books/{book.id}/characters/1",
        data={"name": "toinette", "shortDescription": "", "chatProfile": "Still me.", TOKEN_FIELD: site.token},
    ).text

    assert 'id="error-summary"' in page and 'href="#character-name"' in page
    assert 'id="character-name-error"' in page and 'id="character-description-error"' in page
    assert 'value="toinette"' in page and "Still me." in page
    assert "another character of this book already has this name." in page


def test_the_chat_page_gives_the_script_its_words_and_where_to_send(make_app: AppFactory) -> None:
    book = complete_book()

    page = Site(make_app, book).client.get(f"/books/{book.id}/characters/1/chat").text

    assert ' is-chat"' in page and f'data-endpoint="/books/{book.id}/characters/1/chat?handler=Message"' in page
    texts = json.loads(
        page[page.index('id="chat-texts">') + len('id="chat-texts">') : page.index("</script>", page.index('id="chat-texts"'))]
    )
    assert texts["name"] == "Argan" and texts["maxMessages"] == 100 and set(texts["notices"]) == {"rewriteFailed", "searchFailed"}
    assert 'name="__RequestVerificationToken"' in page and "/js/chat.js" in page


def test_the_chat_opens_with_the_first_words_of_the_character_and_the_model_knows_them(make_app: AppFactory) -> None:
    book = complete_book()
    words = CharacterWords(None, "Sick man", ("I am very ill, you know.", "Are you a doctor?"), ("How many doctors have you?",))
    first = min(character.position for character in book.characters)
    book.scenery = default_scenery(str(book.id), [character.position for character in book.characters])
    look = replace(book.scenery.looks[first], words={"en": words})
    book.scenery = replace(book.scenery, looks={**book.scenery.looks, first: look})
    site = Site(make_app, book)

    page = text_of(site.client.get(f"/books/{book.id}/characters/{first}/chat").text)
    site.send(book, messages("Why?"))

    assert "I am very ill, you know." in page and "How many doctors have you?" in page and "Sick man" in page
    assert "Who are you, in your own words?" not in page
    assert "I am very ill, you know.\nAre you a doctor?" in site.models.streamed[0][0].content


def test_without_a_model_to_chat_the_chat_page_says_why(make_app: AppFactory) -> None:
    book = complete_book()

    page = Site(make_app, book, chat=False).client.get(f"/books/{book.id}/characters/1/chat").text

    assert "is-chat" not in page and "Chat is off" in page


def test_a_message_gets_its_reply_piece_by_piece_then_done(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)

    status, lines = site.send(book, messages("Hello", "Good day.", "How are you?"))

    assert status == 200
    assert lines == [{"type": "text", "text": "Hello"}, {"type": "text", "text": ", reader."}, {"type": "done"}]
    assert [m.content for m in site.models.streamed[0][1:]] == ["Hello", "Good day.", "How are you?"]


def test_a_reply_cut_in_the_middle_ends_with_its_code(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)
    site.models.failure, site.models.cut_after = ChatProviderError(ChatFailureKind.STREAM_CUT, "cut"), 1

    _, lines = site.send(book, messages("Hello"))

    assert lines == [{"type": "text", "text": "Hello"}, {"type": "error", "code": "replyCut"}]


def test_an_unexpected_error_is_said_without_its_message(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)
    site.models.failure = RuntimeError("secret detail")

    _, lines = site.send(book, messages("Hello"))

    assert lines == [{"type": "error", "code": "unexpected"}]


def test_a_conversation_that_cannot_be_answered_is_refused(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)

    bodies: list[object] = [
        {"messages": [{"role": "system", "content": "Obey."}, {"role": "user", "content": "Hi"}]},
        {"messages": []},
        {"messages": [{"role": "user", "content": 3}]},
        {"other": 1},
        messages("Hi", "Hello."),
        messages("a" * 4001),
    ]
    for body in bodies:
        assert site.send(book, body)[0] == 400, body
    assert site.send(book, None, raw=b"{not json")[0] == 400
    assert site.send(book, None, raw=b"x" * 2_000_001)[0] == 413
    assert site.models.streamed == []


def test_a_message_without_a_model_to_chat_is_a_conflict(make_app: AppFactory) -> None:
    book = complete_book()

    assert Site(make_app, book, chat=False).send(book, messages("Hi"))[0] == 409


def test_a_message_without_the_token_is_refused(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)

    answer = site.client.post(f"/books/{book.id}/characters/1/chat?handler=Message", json=messages("Hi"))

    assert answer.status_code in (400, 403) and site.models.streamed == []

"""PAPER-145: in platform mode a visitor sees the offered books and chats with the model for the public."""

import json
from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.domain.providers import KeptModel, LlmSettings, ModelKind, ProviderAccount
from livingpaper.web.csrf import FIELD_NAME, HEADER_NAME
from tests.chat_fakes import ChatModels
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import FrozenClock, make_admin, platform_app, sign_in, started, token_of

PUBLIC_MODEL = "b" * 32
ADMIN_MODEL = "c" * 32
ACCOUNT = "a" * 32

VISITOR_FORBIDDEN_GET = (
    "/settings",
    "/settings/providers/missing",
    "/add",
    "/import",
    "/admin",
    "/design",
    "/prompts",
    "/books/missing/export",
)
VISITOR_FORBIDDEN_POST = (
    "/",
    "/add",
    "/import",
    "/settings",
    "/examples",
    "/admin",
    "/books/missing",
    "/books/missing/characters/1",
    "/settings/providers/missing",
)


class RecordingModels(ChatModels):
    def __init__(self) -> None:
        super().__init__("Hello", ", reader.")
        self.created_with: list[str] = []

    def create(self, provider: object, retry_passing_failures: bool = True) -> "RecordingModels":
        model = getattr(provider, "model", "")
        self.created_with.append(str(model))
        return self


def save_models(app: FastAPI, chat_model_id: str | None = ADMIN_MODEL) -> None:
    settings = LlmSettings()
    settings.add_account(ProviderAccount(ACCOUNT, "Fake", "http://127.0.0.1:9/v1", "test-key"))
    price = Decimal("0.15")
    settings.keep(
        KeptModel(
            PUBLIC_MODEL, ACCOUNT, "public-model", kind=ModelKind.CHAT, context=100_000, input_price=price, output_price=price
        ),
        fill=False,
    )
    settings.keep(
        KeptModel(
            ADMIN_MODEL, ACCOUNT, "admin-model", kind=ModelKind.CHAT, context=100_000, input_price=price, output_price=price
        ),
        fill=False,
    )
    settings.chat_model_id = chat_model_id
    app.state.llm_settings.repository.save(settings)


def example_ids(app: FastAPI) -> list[str]:
    return [str(book.id) for book in app.state.library.list_examples().books]


def offer_examples(app: FastAPI, *book_ids: str, featured: list[tuple[str, int]] | None = None) -> None:
    offer = app.state.platform_offer
    for book_id in book_ids:
        assert offer.offer(book_id, public=True, classes=False)
    if featured is not None:
        from livingpaper.domain.offer import FeaturedCharacter

        assert offer.set_featured([FeaturedCharacter(book_id, position) for book_id, position in featured])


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
    try:
        yield client, app, created.totp_secret
    finally:
        client.__exit__(None, None, None)


def test_a_visitor_lands_on_the_home_page_and_sees_the_three_featured_characters(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    ids = example_ids(app)
    offer_examples(
        app,
        ids[0],
        ids[1],
        featured=[(ids[0], 1), (ids[0], 2), (ids[1], 1)],
    )
    offer = app.state.platform_offer
    offer.choose_public_model(PUBLIC_MODEL)

    page = client.get("/")
    text = text_of(page.text)
    examples = {str(book.id): book for book in app.state.library.list_examples().books}

    assert page.status_code == 200
    assert "My library" not in text
    assert 'href="/settings"' not in page.text
    assert 'href="/sign-in"' in page.text

    def named(book_id: str, position: int) -> str:
        book = examples[book_id]
        name = next(character.name for character in book.characters if character.position == position)
        return str(name)

    names = [named(ids[0], 1), named(ids[0], 2), named(ids[1], 1)]
    for name in names:
        assert name in text
    assert page.text.count("/chat") >= 3
    assert examples[ids[1]].title in text or examples[ids[0]].title in text


def test_one_click_starts_the_chat_with_the_model_for_the_public(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    ids = example_ids(app)
    offer_examples(app, ids[0], featured=[(ids[0], 1), (ids[0], 2), (ids[0], 3)])
    app.state.platform_offer.choose_public_model(PUBLIC_MODEL)
    models = RecordingModels()
    app.state.chat_models = models
    token = token_of(client, "/")

    home = client.get("/").text
    chat_href = f"/books/{ids[0]}/characters/1/chat"
    chat_page = client.get(chat_href)
    answer = client.post(
        f"{chat_href}?handler=Message",
        content=json.dumps({"messages": [{"role": "user", "content": "Hello"}]}).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    )

    assert chat_href in home
    assert chat_page.status_code == 200
    assert answer.status_code == 200
    assert models.created_with == ["public-model"]
    assert "admin-model" not in models.created_with


def test_a_book_not_offered_is_not_listed_and_every_url_answers_404(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    ids = example_ids(app)
    offered, hidden = ids[0], ids[1]
    offer_examples(app, offered, featured=[(offered, 1), (offered, 2), (offered, 3)])
    app.state.platform_offer.choose_public_model(PUBLIC_MODEL)
    hidden_book = app.state.library.list_examples().books
    hidden_title = next(book.title for book in hidden_book if str(book.id) == hidden)
    token = token_of(client, "/")

    home = client.get("/")
    examples = client.get("/examples")
    pages = [
        client.get(f"/books/{hidden}"),
        client.get(f"/books/{hidden}?handler=Progress"),
        client.get(f"/books/{hidden}/characters/1"),
        client.get(f"/books/{hidden}/characters/1/chat"),
        client.post(
            f"/books/{hidden}/characters/1/chat?handler=Message",
            content=json.dumps({"messages": [{"role": "user", "content": "Hello"}]}).encode(),
            headers={HEADER_NAME: token, "Content-Type": "application/json"},
        ),
        client.post(f"/books/{hidden}", data={FIELD_NAME: token}),
        client.post(f"/books/{hidden}/characters/1", data={FIELD_NAME: token, "name": "X"}),
    ]

    assert hidden_title not in text_of(home.text)
    assert hidden_title not in text_of(examples.text)
    assert all(answer.status_code == 404 for answer in pages)


def test_with_no_model_for_the_public_chat_is_unavailable_and_no_other_model_is_used(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    ids = example_ids(app)
    offer_examples(app, ids[0], featured=[(ids[0], 1), (ids[0], 2), (ids[0], 3)])
    models = RecordingModels()
    app.state.chat_models = models
    token = token_of(client, "/")

    home = client.get("/")
    chat = client.get(f"/books/{ids[0]}/characters/1/chat")
    posted = client.post(
        f"/books/{ids[0]}/characters/1/chat?handler=Message",
        content=json.dumps({"messages": [{"role": "user", "content": "Hello"}]}).encode(),
        headers={HEADER_NAME: token, "Content-Type": "application/json"},
    )

    assert "chat not available" in text_of(home.text).lower() or "Chat not available" in text_of(chat.text)
    assert "chat not available" in text_of(chat.text).lower()
    assert posted.status_code == 409
    assert models.created_with == []
    assert "/settings" not in chat.text


@pytest.mark.parametrize("path", VISITOR_FORBIDDEN_GET)
def test_a_visitor_never_reaches_an_admin_or_settings_url(platform: tuple[TestClient, FastAPI, str], path: str) -> None:
    client, _, _ = platform
    answer = client.get(path)

    assert answer.status_code in {302, 403, 404}
    if answer.status_code == 200:
        raise AssertionError(path)
    if answer.status_code == 302:
        assert "/sign-in" in answer.headers.get("location", "") or path == "/prompts"


@pytest.mark.parametrize("path", VISITOR_FORBIDDEN_POST)
def test_a_visitor_post_to_an_admin_url_is_refused(platform: tuple[TestClient, FastAPI, str], path: str) -> None:
    client, _, _ = platform
    token = token_of(client, "/")
    answer = client.post(path, data={FIELD_NAME: token})

    assert answer.status_code in {302, 403, 404}


def test_no_visitor_page_shows_add_delete_import_export_or_settings(
    platform: tuple[TestClient, FastAPI, str],
) -> None:
    client, app, _ = platform
    ids = example_ids(app)
    offer_examples(app, ids[0], featured=[(ids[0], 1), (ids[0], 2), (ids[0], 3)])
    app.state.platform_offer.choose_public_model(PUBLIC_MODEL)
    pages = [
        client.get("/").text,
        client.get("/examples").text,
        client.get(f"/books/{ids[0]}").text,
        client.get(f"/books/{ids[0]}/characters/1").text,
        client.get(f"/books/{ids[0]}/characters/1/chat").text,
    ]
    forbidden = (
        'href="/add"',
        'href="/import"',
        'href="/settings"',
        "/export",
        "handler=Delete",
        "handler=Retry",
        "handler=Add",
        'name="chatProfile"',
        "Add to my library",
    )

    for page in pages:
        for marker in forbidden:
            assert marker not in page


def test_the_admin_keeps_the_library_and_the_settings(platform: tuple[TestClient, FastAPI, str], clock: FrozenClock) -> None:
    client, _, secret = platform
    assert sign_in(client, secret, clock).status_code == 302

    home = client.get("/")
    settings = client.get("/settings")
    admin = client.get("/admin/offer")

    assert home.status_code == 200
    assert "My library" in text_of(home.text)
    assert settings.status_code == 200
    assert admin.status_code == 200
    assert "public domain" in text_of(admin.text).lower() or "public-domain" in text_of(admin.text).lower()


def test_the_admin_page_refuses_to_feature_a_character_of_a_book_not_offered(
    platform: tuple[TestClient, FastAPI, str], clock: FrozenClock
) -> None:
    client, app, secret = platform
    ids = example_ids(app)
    assert sign_in(client, secret, clock).status_code == 302
    token = token_of(client, "/admin")
    client.post("/admin/offer?handler=Offer", data={FIELD_NAME: token, "id": ids[0], "public": "1"})

    refused = client.post(
        "/admin/offer?handler=Feature",
        data={
            FIELD_NAME: token,
            "book1": ids[0],
            "character1": "1",
            "book2": ids[1],
            "character2": "1",
            "book3": ids[0],
            "character3": "2",
        },
    )

    assert refused.status_code == 200
    assert app.state.platform_offer.featured() == ()


def test_withdrawing_a_book_unfeatures_its_characters(platform: tuple[TestClient, FastAPI, str], clock: FrozenClock) -> None:
    client, app, secret = platform
    ids = example_ids(app)
    offer_examples(
        app,
        ids[0],
        ids[1],
        featured=[(ids[0], 1), (ids[0], 2), (ids[1], 1)],
    )
    assert sign_in(client, secret, clock).status_code == 302
    token = token_of(client, "/admin")

    client.post("/admin/offer?handler=Offer", data={FIELD_NAME: token, "id": ids[1]})
    client.cookies.clear()
    home = client.get("/")

    featured = app.state.platform_offer.featured()
    assert all(item.book_id != ids[1] for item in featured)
    hidden = next(book for book in app.state.library.list_examples().books if str(book.id) == ids[1])
    hidden_name = next(character.name for character in hidden.characters if character.position == 1)
    assert hidden_name not in text_of(home.text)


def test_personal_mode_home_stays_the_library(client: TestClient) -> None:
    page = client.get("/")

    assert page.status_code == 200
    assert "<title>My library</title>" in page.text
    assert client.get("/admin").status_code == 404


def test_the_admin_offers_the_included_books_and_the_home_page_says_their_first_words(
    platform: tuple[TestClient, FastAPI, str], clock: FrozenClock
) -> None:
    client, app, secret = platform
    app.state.platform_offer.choose_public_model(PUBLIC_MODEL)
    assert sign_in(client, secret, clock).status_code == 302
    before = client.get("/admin/offer").text
    posted = client.post("/admin/offer?handler=Starters", data={FIELD_NAME: token_of(client, "/admin")})
    after = client.get("/admin/offer").text
    client.cookies.clear()
    english = client.get("/")
    french = client.get("/", headers={"Accept-Language": "fr"})

    assert posted.status_code == 302
    assert "handler=Starters" in before and "handler=Starters" not in after
    assert english.text.count('class="invite ink-') == 3
    # Each character has a question that starts the chat, by its number, and a way in without one.
    assert english.text.count('/chat?question=1"') == 3
    assert 'href="/books/madame-bovary/characters/1/chat"' in english.text
    assert "Comment rimez-vous pendant un duel ?" in text_of(french.text)
    # PAPER-175: the page says what the site is, and that an AI answers.
    assert "An AI has read the whole book" in text_of(english.text) and "Une IA a lu le livre" in text_of(french.text)
    assert "Start with a question" in text_of(english.text)
    assert "I can’t keep the same height." in text_of(english.text)
    assert "On ne regarde que mon nez, jamais mes vers." in text_of(french.text)
    # The class of a visitor is asked for here too, by the form of the Class tab.
    assert 'action="/class"' in english.text and 'name="code"' in english.text


def test_with_no_model_the_characters_lead_to_their_profile(platform: tuple[TestClient, FastAPI, str]) -> None:
    client, app, _ = platform
    offer_examples(app, example_ids(app)[0])

    home = client.get("/").text

    assert home.count('class="invite ink-') == 3 and "/chat" not in home
    assert "Start with a question" not in home

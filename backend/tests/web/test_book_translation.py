"""PAPER-164: the button of the page of a book that has its texts translated, once, and the pages in the language of the reader."""

import json

from fastapi.testclient import TestClient

from livingpaper.application.chat_models import ChatFailureKind, ChatProviderError
from livingpaper.domain.book import Book
from tests.samples import complete_book
from tests.web.conftest import AppFactory
from tests.web.test_character_and_chat_pages import TOKEN_FIELD, Site

FRENCH = {"accept-language": "fr"}


def _reply(book: Book) -> str:
    characters = [{"position": item.position, "shortDescription": f"Traduit {item.position}"} for item in book.characters]
    return json.dumps({"summary": "Un phare en Bretagne.", "characters": characters})


def _translate(site: Site, book: Book, language: str = "fr") -> tuple[int, str]:
    data = {TOKEN_FIELD: site.token, "language": language}
    answer = site.client.post(f"/books/{book.id}?handler=Translate", data=data, headers=FRENCH)
    return answer.status_code, answer.text


def test_a_book_is_translated_once_and_shown_in_the_language_of_the_reader(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)
    site.models.rewritten = _reply(book)
    address = f"/books/{book.id}"
    before = site.client.get(address, headers=FRENCH).text
    first, _ = _translate(site, book)
    calls = len(site.models.completed)
    second, _ = _translate(site, book)
    french = site.client.get(address, headers=FRENCH).text
    english = site.client.get(address).text

    assert "handler=Translate" in before and book.summary and f'lang="en">{book.summary}' in before
    assert (first, second, len(site.models.completed)) == (302, 302, calls)
    assert 'lang="fr">Un phare en Bretagne.' in french and 'lang="fr">Traduit 1' in french
    assert "handler=Translate" not in french and "Traduit" not in english and book.summary in english
    assert "Traduit 1" in site.client.get(f"{address}/characters/1", headers=FRENCH).text
    assert "Traduit 1" in site.client.get(f"{address}/characters/1/chat", headers=FRENCH).text


def test_a_translation_that_fails_changes_nothing_and_says_so(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)
    site.models.rewritten = "not json"
    unreadable, page = _translate(site, book)
    site.models.rewritten = ChatProviderError(ChatFailureKind.HTTP, "no", 500)
    failed, _ = _translate(site, book)
    site.app.state.translating.add((str(book.id), "fr"))
    busy, busy_page = _translate(site, book)
    unknown, _ = _translate(site, book, "de")

    assert (unreadable, failed, busy, unknown) == (200, 200, 200, 404)
    assert "Rien n\u2019a \u00e9t\u00e9 chang\u00e9" in page and "en cours de traduction" in busy_page
    kept = site.app.state.library.books.get(book.id)
    assert kept is not None and kept.translations == {}


def test_a_description_that_is_changed_loses_its_translation_only(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)
    site.models.rewritten = _reply(book)
    _translate(site, book)
    first = book.characters[0]
    form = {TOKEN_FIELD: site.token, "name": first.name, "shortDescription": "Someone new.", "chatProfile": first.chat_profile}
    site.client.post(f"/books/{book.id}/characters/{first.position}", data=form)
    page = site.client.get(f"/books/{book.id}", headers=FRENCH).text

    assert 'lang="en">Someone new.' in page and "Traduit 1" not in page
    assert "Un phare en Bretagne." in page and "handler=Translate" in page


def test_an_example_is_shown_in_french_and_offers_no_translation(client: TestClient) -> None:
    page = client.get("/books/madame-bovary", headers=FRENCH).text

    assert "L\u2019h\u00e9ro\u00efne du roman" in page and "handler=Translate" not in page

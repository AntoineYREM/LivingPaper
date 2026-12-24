"""The page of a book and of an example (the .NET BookPageTests and ExamplesTests that need no change of a book)."""

from fastapi.testclient import TestClient

from livingpaper.domain.book import Book, BookStatus, Character
from tests.samples import complete_book, new_book
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import add_books, text_of


def client_of(make_app: AppFactory, *books: Book, **settings: object) -> TestClient:
    app = make_app(**settings)
    add_books(app, *books)
    return TestClient(app, follow_redirects=False)


def test_a_finished_book_shows_its_spoiler_warning_its_characters_most_important_first_and_its_summary(
    make_app: AppFactory,
) -> None:
    book = complete_book()
    book.characters.reverse()

    page = client_of(make_app, book).get(f"/books/{book.id}").text

    assert "<title>Le Malade imaginaire</title>" in page
    assert page.index('class="spoilers"') < page.index('class="cast"') < page.index("France, 1673")
    assert page.index("Argan") < page.index("Toinette")
    assert f'href="/books/{book.id}/characters/1"' in page
    assert '<p class="cast__note" lang="en">' in page and '<p class="dropcap" lang="en">' in page


def test_the_facts_of_the_analysis_are_shown(make_app: AppFactory) -> None:
    book = complete_book()

    text = text_of(client_of(make_app, book).get(f"/books/{book.id}").text)

    assert "gpt-5-nano" in text and "OpenAI" in text
    assert "4 min" in text or "4 minutes" in text
    assert "1,200" in text


def test_a_book_with_skipped_parts_says_so(make_app: AppFactory) -> None:
    book = complete_book()

    page = client_of(make_app, book).get(f"/books/{book.id}").text

    assert 'class="alert alert--warning"' in page


def test_without_a_model_to_chat_there_is_no_chat_button_and_one_note_says_why(make_app: AppFactory) -> None:
    book = complete_book()

    page = client_of(make_app, book).get(f"/books/{book.id}").text

    assert "/chat" not in page
    assert page.count('href="/settings"') == 2  # the running head and the note


def test_a_book_that_is_not_done_has_nothing_to_spoil_and_shows_its_chapters(make_app: AppFactory) -> None:
    book = new_book()
    book.status = BookStatus.FAILED
    book.error_code = "ModelRefused"
    book.parts_total = 12
    book.parts_done = 12
    book.profiles_total = 10
    book.profiles_done = 4

    page = client_of(make_app, book).get(f"/books/{book.id}").text

    assert 'class="spoilers"' not in page
    assert (
        page.index('class="entry__problem"') < page.index(f'action="/books/{book.id}?handler=Retry"') < page.index('class="toc"')
    )
    assert page.count('class="toc__item') == 4
    assert "toc__item--stopped" in page and "--share: 0.4" in page
    assert 'data-state="stopped"' in page and "data-refresh-url" not in page


def test_the_progress_can_be_fetched_alone(make_app: AppFactory) -> None:
    book = new_book()

    fragment = client_of(make_app, book).get(f"/books/{book.id}?handler=Progress")

    assert fragment.status_code == 200
    assert "<html" not in fragment.text and '<ol class="toc">' in fragment.text


def test_a_book_that_is_not_there_is_a_friendly_404(make_app: AppFactory) -> None:
    client = client_of(make_app)

    for address in ("/books/nothing-here", "/books/not%20an%20id", "/no/such/page"):
        page = client.get(address)
        assert page.status_code == 404, address
        assert '<a class="button" href="/">' in page.text
        assert "<title>" in page.text


def test_an_example_opens_read_only_with_the_way_back_to_the_examples(make_app: AppFactory) -> None:
    client = client_of(make_app)
    example = client.app.state.library.list_examples().books[0]  # type: ignore[attr-defined]

    page = client.get(f"/books/{example.id}").text

    assert '<p class="crumb"><a href="/examples">' in page
    assert 'action="/examples?handler=Add"' in page
    assert 'class="cast"' in page
    assert "handler=Retry" not in page and "handler=Delete" not in page


def test_the_page_is_translated_and_texts_are_encoded(make_app: AppFactory) -> None:
    book = complete_book()
    book.characters[0] = Character(1, "<b>Argan</b>", "A hypochondriac.", "I am Argan.")
    client = client_of(make_app, book, languages="en,fr")
    client.cookies.set("lp_lang", "fr")

    page = client.get(f"/books/{book.id}").text

    assert '<html lang="fr">' in page
    assert "&lt;b&gt;Argan&lt;/b&gt;" in page
    assert "1 200" in page
    assert '<form class="language" method="post" action="/language"' in page

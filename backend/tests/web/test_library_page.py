"""My library (the .NET BooksPageTests and HomePageTests that need no change of a book)."""

import re
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from livingpaper.domain.book import Book, BookStatus
from tests.samples import NOW, complete_book, new_book
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import add_books, text_of


def client_of(make_app: AppFactory, *books: Book, **settings: object) -> TestClient:
    app = make_app(**settings)
    add_books(app, *books)
    return TestClient(app, follow_redirects=False)


def test_the_library_answers_with_the_name_of_the_project_and_its_version(make_app: AppFactory) -> None:
    page = client_of(make_app).get("/")

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "<title>My library</title>" in page.text
    assert "LivingPaper" in page.text
    assert re.search(r'<p class="figures">LivingPaper, version \d+\.\d+\.\d+</p>', page.text)


def test_an_empty_library_leads_to_the_examples(make_app: AppFactory) -> None:
    page = client_of(make_app).get("/").text

    assert '<a class="button" href="/examples">' in page
    assert '<h2 id="books" class="visually-hidden">' in page


def test_with_no_book_and_no_example_the_page_offers_to_add_one(make_app: AppFactory, tmp_path: Path) -> None:
    page = client_of(make_app, examples_directory=tmp_path / "none").get("/").text

    assert 'class="empty__title"' in page
    assert 'href="/add"' in page and 'href="/import"' in page
    assert 'class="visually-hidden"' not in page


def test_the_library_lists_every_book_with_its_status_and_a_link_to_its_page(make_app: AppFactory) -> None:
    done = complete_book()
    waiting = new_book(NOW + timedelta(hours=1), "Phèdre")

    page = client_of(make_app, done, waiting).get("/").text

    assert f'href="/books/{done.id}"' in page and f'href="/books/{waiting.id}"' in page
    assert page.index("Phèdre") < page.index("Le Malade imaginaire")
    assert "status--ready" in page
    assert "2 characters" in text_of(page)
    assert f'href="/books/{done.id}/export" download' in page


def test_a_book_waiting_but_not_in_a_queue_is_shown_interrupted_with_a_retry_button(make_app: AppFactory) -> None:
    page = client_of(make_app, new_book()).get("/").text

    assert "status--failed" in page
    assert 'action="/?handler=Retry"' in page


def test_a_failed_book_says_what_went_wrong_and_offers_to_retry(make_app: AppFactory) -> None:
    failed = new_book()
    failed.status = BookStatus.FAILED
    failed.error_code = "ModelUnreachable"
    gone = new_book(title="Gone")
    gone.status = BookStatus.FAILED
    gone.error_code = "TextMissing"

    page = client_of(make_app, failed, gone).get("/").text

    assert page.count('action="/?handler=Retry"') == 1
    assert page.count('class="entry__problem"') == 2


def test_deleting_asks_for_confirmation_without_script_and_every_form_carries_the_token(make_app: AppFactory) -> None:
    page = client_of(make_app, complete_book()).get("/").text

    assert '<details class="confirm">' in page
    forms = page.count("<form ")
    assert forms >= 1
    assert page.count('name="__RequestVerificationToken"') == forms


def test_a_book_file_that_cannot_be_read_is_reported_and_left_alone(make_app: AppFactory, tmp_path: Path) -> None:
    client = client_of(make_app, complete_book())
    broken = tmp_path / "data" / "books" / "broken.json"
    broken.write_text("{ broken", encoding="utf-8")

    page = client.get("/")

    assert page.status_code == 200
    assert 'role="alert"' in page.text and "broken.json" in page.text
    assert broken.read_text(encoding="utf-8") == "{ broken"


def test_when_no_model_analyzes_the_page_warns_that_books_will_wait(make_app: AppFactory) -> None:
    page = client_of(make_app).get("/").text

    assert 'class="alert alert--warning"' in page and 'href="/settings"' in page


def test_the_list_can_be_fetched_alone_for_the_automatic_refresh(make_app: AppFactory) -> None:
    running = new_book()
    running.status = BookStatus.RUNNING
    running.parts_total = 10
    running.parts_done = 3
    client = client_of(make_app, running)

    fragment = client.get("/?handler=List")

    assert fragment.status_code == 200
    assert "<html" not in fragment.text
    assert '<ul class="contents"' in fragment.text
    assert 'data-refresh-url="/?handler=List"' in client.get("/").text


def test_the_texts_of_the_books_are_encoded(make_app: AppFactory) -> None:
    book = complete_book()
    book.title = "<script>alert(1)</script>"

    page = client_of(make_app, book).get("/").text

    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_a_notice_is_shown_once(make_app: AppFactory) -> None:
    client = client_of(make_app)
    client.cookies.set("lp_notice", "eyJraW5kIjogImRlbGV0ZWQiLCAidGl0bGUiOiAiUGhcdTAwZThkcmUifQ==")

    page = client.get("/")

    assert "Phèdre" in text_of(page.text)
    assert 'lp_notice=""' in page.headers["set-cookie"]

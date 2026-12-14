from pathlib import Path

from fastapi.testclient import TestClient

from tests.samples import complete_book
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import add_books


def test_the_examples_page_lists_the_examples_by_title_read_only_with_a_link_and_an_add_button(make_app: AppFactory) -> None:
    client = TestClient(make_app())
    titles = [book.title for book in client.app.state.library.list_examples().books]  # type: ignore[attr-defined]

    page = client.get("/examples").text

    assert [page.index(title.replace("'", "&#39;")) for title in titles] == sorted(
        page.index(title.replace("'", "&#39;")) for title in titles
    )
    assert page.count('action="/examples?handler=Add"') == len(titles) >= 3
    assert "handler=Delete" not in page
    assert '<a href="/examples" aria-current="page">' in page


def test_with_no_example_the_page_says_so(make_app: AppFactory, tmp_path: Path) -> None:
    page = TestClient(make_app(examples_directory=tmp_path)).get("/examples").text

    assert 'class="empty__title"' in page


def test_the_examples_are_not_in_the_library(make_app: AppFactory) -> None:
    app = make_app()
    add_books(app, complete_book())

    page = TestClient(app).get("/").text

    assert page.count('class="contents__item"') == 1

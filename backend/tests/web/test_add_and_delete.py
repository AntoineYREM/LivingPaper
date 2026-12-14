"""Sending a book and deleting one (the .NET AddPageTests and the Delete of the library)."""

from pathlib import Path

from fastapi.testclient import TestClient

from livingpaper.application.book_service import MAX_BOOK_BYTES
from tests import test_books
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of

TOKEN_FIELD = "__RequestVerificationToken"


def client_and_token(make_app: AppFactory) -> tuple[TestClient, str]:
    client = TestClient(make_app(), follow_redirects=False)
    page = client.get("/add").text
    start = page.index(f'name="{TOKEN_FIELD}" value="') + len(f'name="{TOKEN_FIELD}" value="')
    return client, page[start : page.index('"', start)]


def send(client: TestClient, token: str, content: bytes, name: str = "phare.epub", **fields: str) -> tuple[int, str, str]:
    answer = client.post("/add", data={TOKEN_FIELD: token, **fields}, files={"file": (name, content, "application/octet-stream")})
    return answer.status_code, answer.headers.get("location", ""), answer.text


def test_the_page_says_analysis_is_off_with_no_model_and_asks_for_a_file(make_app: AppFactory) -> None:
    page = TestClient(make_app()).get("/add").text

    assert 'enctype="multipart/form-data"' in page and 'name="file" type="file"' in page
    assert "An EPUB or a PDF, up to 20 MB." in text_of(page)
    assert 'class="alert alert--warning"' in page


def test_a_book_sent_opens_its_page_with_a_notice_and_its_text_is_kept_apart(make_app: AppFactory, tmp_path: Path) -> None:
    client, token = client_and_token(make_app)

    status, location, _ = send(client, token, test_books.epub())

    assert (status, location) == (302, "/books/the-lighthouse")
    page = text_of(client.get(location).text)
    assert "The Lighthouse" in page
    assert (tmp_path / "data" / "uploads" / "the-lighthouse.txt").read_text(encoding="utf-8").startswith("Chapter one")
    assert "Chapter one" not in (tmp_path / "data" / "books" / "the-lighthouse.json").read_text(encoding="utf-8")


def test_a_refused_file_is_said_beside_the_field_and_the_title_typed_is_kept(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)

    status, _, page = send(client, token, b"Just a text file.", "book.pdf", title="My <title>", replace="true")

    assert status == 200
    assert '<p class="field__error" id="book-file-error">Error: This file is neither an EPUB nor a PDF.' in page
    assert 'value="My &lt;title&gt;"' in page and 'checked="checked"' in page


def test_a_title_already_there_asks_for_replace(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)
    send(client, token, test_books.epub())

    _, _, page = send(client, token, test_books.epub())
    status, location, _ = send(client, token, test_books.epub(), replace="true")

    assert "A book with this title is already there." in text_of(page)
    assert (status, location) == (302, "/books/the-lighthouse")


def test_no_file_is_refused_as_empty(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)

    page = client.post("/add", data={TOKEN_FIELD: token}).text

    assert "No file was sent." in text_of(page)


def test_a_request_too_large_is_never_read_and_the_form_says_why(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)

    status, location, _ = send(client, token, b"%PDF-" + b"x" * (MAX_BOOK_BYTES + 6 * 1024 * 1024))

    assert (status, location) == (302, "/add?refused=tooLarge")
    assert "Error: This file is larger than 20 MB." in text_of(client.get(location).text)


def test_a_file_a_little_over_the_limit_is_refused_by_the_service(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)

    _, _, page = send(client, token, b"%PDF-" + b"x" * MAX_BOOK_BYTES)

    assert "This file is larger than 20 MB." in text_of(page)


def test_deleting_a_book_removes_it_and_its_text_and_says_so(make_app: AppFactory, tmp_path: Path) -> None:
    client, token = client_and_token(make_app)
    send(client, token, test_books.epub())

    answer = client.post("/?handler=Delete", data={TOKEN_FIELD: token, "id": "the-lighthouse"})

    assert (answer.status_code, answer.headers["location"]) == (302, "/")
    assert "The Lighthouse was deleted." in text_of(client.get("/").text)
    assert not (tmp_path / "data" / "uploads" / "the-lighthouse.txt").exists()
    assert client.post("/?handler=Delete", data={TOKEN_FIELD: token, "id": "the-lighthouse"}).status_code == 404
    assert client.post("/?handler=Delete", data={TOKEN_FIELD: token, "id": "../x"}).status_code == 404


def test_an_example_cannot_be_deleted(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)

    assert client.post("/?handler=Delete", data={TOKEN_FIELD: token, "id": "le-malade-imaginaire"}).status_code == 404

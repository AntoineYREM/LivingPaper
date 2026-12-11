"""Downloading a book, importing one and copying an example into the library (the .NET ExportEndpointTests, ImportPageTests and
ExamplesPageTests)."""

import json

from fastapi.testclient import TestClient

from livingpaper.application.book_archive import MAX_IMPORT_BYTES
from livingpaper.domain.book import BookId, BookStatus
from livingpaper.persistence.json_book_archive import JsonBookArchive
from tests.samples import complete_book
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import add_books, text_of

TOKEN_FIELD = "__RequestVerificationToken"


def client_and_token(make_app: AppFactory, page: str = "/import") -> tuple[TestClient, str]:
    client = TestClient(make_app(), follow_redirects=False)
    html = client.get(page).text
    start = html.index(f'name="{TOKEN_FIELD}" value="') + len(f'name="{TOKEN_FIELD}" value="')
    return client, html[start : html.index('"', start)]


def send(client: TestClient, token: str, content: bytes, **fields: str) -> tuple[int, str, str]:
    answer = client.post(
        "/import", data={TOKEN_FIELD: token, **fields}, files={"file": ("book.json", content, "application/json")}
    )
    return answer.status_code, answer.headers.get("location", ""), answer.text


def malade_file() -> bytes:
    book = complete_book()
    book.id = BookId.parse("le-malade-imaginaire-2")
    return JsonBookArchive().export(book)


# ---- Export ----


def test_an_analyzed_book_is_downloaded_as_an_attachment_never_as_a_page(make_app: AppFactory) -> None:
    app = make_app()
    book = complete_book()
    add_books(app, book)

    answer = TestClient(app).get(f"/books/{book.id}/export")

    assert answer.status_code == 200
    assert answer.headers["content-type"] == "application/json"
    assert answer.headers["content-disposition"] == 'attachment; filename="le-malade-imaginaire.json"'
    assert answer.headers["x-content-type-options"] == "nosniff" and answer.headers["cache-control"] == "no-store"
    assert json.loads(answer.content)["id"] == str(book.id)


def test_an_example_is_downloaded_with_its_passages(make_app: AppFactory) -> None:
    answer = TestClient(make_app()).get("/books/cyrano-de-bergerac/export")

    assert answer.status_code == 200 and b'"passageIndex"' in answer.content


def test_a_book_not_analyzed_or_not_there_cannot_be_downloaded(make_app: AppFactory) -> None:
    app = make_app()
    running = complete_book()
    running.status = BookStatus.RUNNING
    add_books(app, running)
    client = TestClient(app)

    for address in (f"/books/{running.id}/export", "/books/nothing/export", "/books/..%2Fsettings/export"):
        assert client.get(address).status_code == 404, address


def test_the_page_of_an_example_warns_that_its_file_holds_the_text(make_app: AppFactory) -> None:
    page = text_of(TestClient(make_app()).get("/books/cyrano-de-bergerac").text)

    assert "This file holds the text of the book, which may be protected by copyright." in page


# ---- Import ----


def test_the_import_page_asks_for_a_file_with_its_limit(make_app: AppFactory) -> None:
    page = TestClient(make_app()).get("/import").text

    assert 'name="file"' in page and 'accept=".json,application/json"' in page and 'name="replace"' in page
    assert "it is 30 MB at most." in text_of(page)


def test_a_file_imported_opens_the_page_of_the_book_with_a_notice(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)

    status, location, _ = send(client, token, malade_file())

    assert (status, location) == (302, "/books/le-malade-imaginaire-2")
    assert "Le Malade imaginaire was imported." in text_of(client.get(location).text)


def test_a_book_already_there_asks_to_tick_replace_then_replaces_it(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)
    send(client, token, malade_file())

    _, _, refused = send(client, token, malade_file())
    status, location, _ = send(client, token, malade_file(), replace="true")

    assert "The library already holds “Le Malade imaginaire”" in text_of(refused)
    assert "Error: A book of the library has the same title or the same identifier." in text_of(refused)
    assert (status, location) == (302, "/books/le-malade-imaginaire-2")
    assert "was imported and replaced" in text_of(client.get(location).text)


def test_a_refused_file_is_said_beside_the_field_naming_the_field_at_fault(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)
    document = json.loads(malade_file())
    document["id"] = "Not A Slug"

    _, _, not_json = send(client, token, b"<html>")
    _, _, invalid = send(client, token, json.dumps(document).encode())
    empty = client.post("/import", data={TOKEN_FIELD: token}).text

    assert "Error: This file is not a LivingPaper book" in text_of(not_json)
    assert 'aria-invalid="true"' in not_json
    assert "Error: This file is not a valid book: id." in text_of(invalid)
    assert "Error: No file was sent, or it is empty." in text_of(empty)


def test_a_request_too_large_is_never_read_and_the_form_says_why(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app)

    status, location, _ = send(client, token, b"{" + b" " * (MAX_IMPORT_BYTES + 2 * 1024 * 1024))

    assert (status, location) == (302, "/import?refused=tooLarge")
    assert "Error: This file is larger than a book of LivingPaper can be: 30 MB" in text_of(client.get(location).text)


def test_importing_needs_the_token(make_app: AppFactory) -> None:
    client = TestClient(make_app(), follow_redirects=False)

    answer = client.post("/import", files={"file": ("book.json", malade_file(), "application/json")})

    assert answer.status_code == 400
    assert client.app.state.library.list().books == []  # type: ignore[attr-defined]


# ---- The examples ----


def test_an_example_added_opens_its_copy_in_the_library(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app, "/examples")

    answer = client.post("/examples?handler=Add", data={TOKEN_FIELD: token, "id": "cyrano-de-bergerac"})

    assert (answer.status_code, answer.headers["location"]) == (302, "/books/cyrano-de-bergerac-2")
    assert "Cyrano de Bergerac was added to your library." in text_of(client.get(answer.headers["location"]).text)


def test_an_example_already_in_the_library_is_refused_with_its_title(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app, "/examples")
    client.post("/examples?handler=Add", data={TOKEN_FIELD: token, "id": "cyrano-de-bergerac"})

    again = client.post("/examples?handler=Add", data={TOKEN_FIELD: token, "id": "cyrano-de-bergerac"})

    assert again.status_code == 200
    assert "A book titled Cyrano de Bergerac is already in your library." in text_of(again.text)


def test_an_unknown_example_is_not_found(make_app: AppFactory) -> None:
    client, token = client_and_token(make_app, "/examples")

    for example_id in ("no-such-book", "../x", ""):
        answer = client.post("/examples?handler=Add", data={TOKEN_FIELD: token, "id": example_id})
        assert answer.status_code == 404, example_id

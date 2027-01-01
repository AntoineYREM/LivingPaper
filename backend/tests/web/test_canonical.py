"""One address per page (PAPER-59): lowercase and plural, the others redirected for good."""

import pytest
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from livingpaper.web.canonical import canonical_path
from tests.web.conftest import AppFactory


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/", "/"),
        ("/Add", "/add"),
        ("/EXAMPLES", "/examples"),
        ("/Book/le-malade", "/books/le-malade"),
        ("/book/le-malade", "/books/le-malade"),
        ("/Book/le-malade/Character/1", "/books/le-malade/characters/1"),
        ("/Book/le-malade/Character/1/Chat", "/books/le-malade/characters/1/chat"),
        ("/Book/le-malade/Export", "/books/le-malade/export"),
        # Only the name of a resource is made plural, never an identifier: /books/book is the book whose id is "book".
        ("/books/book", "/books/book"),
        ("/books/character/character/1", "/books/character/characters/1"),
        # A file keeps its name.
        ("/css/Tokens.css", "/css/Tokens.css"),
        ("/Fonts/EB.woff2", "/Fonts/EB.woff2"),
    ],
)
def test_the_canonical_address(path: str, expected: str) -> None:
    assert canonical_path(path) == expected


def with_route(app: FastAPI) -> FastAPI:
    @app.api_route("/settings", methods=["GET", "POST"])
    def settings() -> PlainTextResponse:
        return PlainTextResponse("settings")

    return app


def test_an_address_with_capitals_is_redirected_for_good_with_its_query(make_app: AppFactory) -> None:
    with TestClient(with_route(make_app()), follow_redirects=False) as client:
        response = client.get("/Settings?draft=abc")

    assert response.status_code == 301
    assert response.headers["location"] == "/settings?draft=abc"


def test_a_post_is_never_redirected_so_a_form_keeps_working(make_app: AppFactory) -> None:
    with TestClient(with_route(make_app()), follow_redirects=False) as client:
        response = client.post("/Settings")

    assert response.status_code != 301
    assert "location" not in response.headers


def test_an_address_with_two_slashes_is_never_redirected_to_another_site(client: TestClient) -> None:
    for address in ("//Evil.example/Page", "///Evil.example/Page"):
        response = client.get(f"http://testserver{address}")

        assert response.status_code == 404, address
        assert "location" not in response.headers, address

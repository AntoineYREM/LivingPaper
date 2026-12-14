"""The language of each request, as in the .NET LanguageMiddleware."""

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from livingpaper.web.localization.middleware import LANGUAGE_COOKIE, localizer_of
from tests.web.conftest import AppFactory


def with_route(app: FastAPI) -> FastAPI:
    @app.get("/hello")
    def hello(request: Request) -> PlainTextResponse:
        return PlainTextResponse(localizer_of(request)("nav.settings"))

    return app


def test_by_default_the_site_is_in_english_whatever_the_browser_or_an_old_cookie_says(make_app: AppFactory) -> None:
    with TestClient(with_route(make_app())) as client:
        client.cookies.set(LANGUAGE_COOKIE, "fr")
        response = client.get("/hello", headers={"Accept-Language": "fr-FR,fr"})

    assert response.text == "Settings"
    assert response.headers["content-language"] == "en"


def test_when_french_is_offered_the_cookie_chooses_it(make_app: AppFactory) -> None:
    with TestClient(with_route(make_app(languages="en,fr"))) as client:
        client.cookies.set(LANGUAGE_COOKIE, "fr")
        response = client.get("/hello")

    assert response.text == "Paramètres"
    assert response.headers["content-language"] == "fr"


def test_the_response_says_it_varies_with_the_browser_language_and_the_cookie(make_app: AppFactory) -> None:
    with TestClient(with_route(make_app())) as client:
        response = client.get("/hello")

    vary = {part.strip().lower() for part in response.headers["vary"].split(",")}
    assert {"accept-language", "cookie"} <= vary

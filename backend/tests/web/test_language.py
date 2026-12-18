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


def test_with_english_alone_the_site_is_in_english_whatever_the_browser_or_an_old_cookie_says(make_app: AppFactory) -> None:
    with TestClient(with_route(make_app(languages="en"))) as client:
        client.cookies.set(LANGUAGE_COOKIE, "fr")
        response = client.get("/hello", headers={"Accept-Language": "fr-FR,fr"})

    assert response.text == "Settings"
    assert response.headers["content-language"] == "en"


def test_by_default_french_is_offered_and_the_cookie_chooses_it(make_app: AppFactory) -> None:
    with TestClient(with_route(make_app())) as client:
        client.cookies.set(LANGUAGE_COOKIE, "fr")
        response = client.get("/hello")

    assert response.text == "Paramètres"
    assert response.headers["content-language"] == "fr"


def test_by_default_a_french_browser_gets_french_and_any_other_gets_english(make_app: AppFactory) -> None:
    with TestClient(with_route(make_app())) as client:
        french = client.get("/hello", headers={"Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"})
        german = client.get("/hello", headers={"Accept-Language": "de-DE"})
        nothing = client.get("/hello")

    assert french.text == "Paramètres"
    assert german.text == "Settings" and nothing.text == "Settings"


def test_the_response_says_it_varies_with_the_browser_language_and_the_cookie(make_app: AppFactory) -> None:
    with TestClient(with_route(make_app())) as client:
        response = client.get("/hello")

    vary = {part.strip().lower() for part in response.headers["vary"].split(",")}
    assert {"accept-language", "cookie"} <= vary

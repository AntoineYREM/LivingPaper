"""Forms and the chat are protected against cross-site request forgery (CSRF)."""

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.testclient import TestClient

from livingpaper.web.csrf import COOKIE_NAME, FIELD_NAME, HEADER_NAME
from livingpaper.web.templating import templates_of
from tests.web.conftest import AppFactory


def with_routes(app: FastAPI) -> FastAPI:
    @app.get("/form")
    def form(request: Request) -> HTMLResponse:
        return HTMLResponse(templates_of(request).render_string(request, "<form>{{ csrf_input() }}</form>"))

    @app.post("/form")
    def post(request: Request) -> PlainTextResponse:
        return PlainTextResponse("accepted")

    return app


def client_of(make_app: AppFactory) -> TestClient:
    return TestClient(with_routes(make_app()), follow_redirects=False)


def token_of(client: TestClient) -> str:
    response = client.get("/form")
    return response.cookies[COOKIE_NAME]


def test_the_cookie_is_http_only_same_site_and_for_the_whole_site(make_app: AppFactory) -> None:
    with client_of(make_app) as client:
        header = client.get("/form").headers["set-cookie"].lower()

    assert COOKIE_NAME in header
    assert "httponly" in header
    assert "samesite=lax" in header
    assert "path=/" in header


def test_the_form_carries_the_token_of_the_cookie_in_a_hidden_field(make_app: AppFactory) -> None:
    with client_of(make_app) as client:
        response = client.get("/form")

    token = response.cookies[COOKIE_NAME]
    assert len(token) >= 32
    assert f'<input type="hidden" name="{FIELD_NAME}" value="{token}">' in response.text


def test_the_token_is_kept_from_one_page_to_the_next(make_app: AppFactory) -> None:
    with client_of(make_app) as client:
        first = token_of(client)
        second = client.get("/form")

    assert "set-cookie" not in second.headers
    assert first in second.text


def test_a_form_posted_with_its_token_is_accepted(make_app: AppFactory) -> None:
    with client_of(make_app) as client:
        token = token_of(client)
        response = client.post("/form", data={FIELD_NAME: token, "name": "x"})

    assert response.status_code == 200
    assert response.text == "accepted"


def test_a_form_without_token_is_refused(make_app: AppFactory) -> None:
    with client_of(make_app) as client:
        token_of(client)
        response = client.post("/form", data={"name": "x"})

    assert response.status_code == 400


def test_a_form_with_another_token_is_refused(make_app: AppFactory) -> None:
    with client_of(make_app) as client:
        token_of(client)
        response = client.post("/form", data={FIELD_NAME: "a" * 43})

    assert response.status_code == 400


def test_a_form_whose_cookie_is_gone_is_refused(make_app: AppFactory) -> None:
    # Another site can put a token in its form, but it cannot give the visitor's browser the cookie that goes with it.
    with client_of(make_app) as client:
        token = token_of(client)
        client.cookies.clear()
        response = client.post("/form", data={FIELD_NAME: token})

    assert response.status_code == 400


def test_the_chat_sends_its_token_in_a_header_with_a_json_body(make_app: AppFactory) -> None:
    with client_of(make_app) as client:
        token = token_of(client)
        accepted = client.post("/form", json={"message": "hi"}, headers={HEADER_NAME: token})
        refused = client.post("/form", json={"message": "hi"})

    assert accepted.status_code == 200
    assert refused.status_code == 400


def test_a_refused_form_is_said_to_have_expired(make_app: AppFactory) -> None:
    with client_of(make_app) as client:
        response = client.post("/form", data={"name": "x"})

    # The page that says so comes with the layout (PAPER-119); until then, its title.
    assert response.status_code == 400
    assert "This form has expired" in response.text

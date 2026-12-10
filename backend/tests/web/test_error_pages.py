"""The page of a request that cannot be answered (the .NET ErrorPagesTests and RoutingTests)."""

from fastapi import APIRouter
from fastapi.testclient import TestClient

from livingpaper.web.pages.errors import page_of_the_form
from tests.web.conftest import AppFactory


def test_a_form_sent_without_a_valid_token_is_said_to_be_expired_and_changes_nothing(make_app: AppFactory) -> None:
    client = TestClient(make_app(languages="en,fr"), follow_redirects=False)

    page = client.post("/language", data={"code": "fr", "returnUrl": "/examples"})

    assert page.status_code == 400
    assert "set-cookie" not in page.headers or "lp_lang" not in page.headers["set-cookie"]
    # The choice of the language shows nothing by itself: the way back is the library.
    assert '<a class="button" href="/">' in page.text
    assert 'class="empty__title"' in page.text


def test_the_way_back_from_an_expired_form_is_its_page_never_another_site() -> None:
    assert page_of_the_form("/examples") == "/examples"
    assert page_of_the_form("/books/cyrano-de-bergerac") == "/books/cyrano-de-bergerac"
    assert page_of_the_form("/Language") == "/"
    assert page_of_the_form("//evil.example/x") == "/"


def test_the_expired_form_is_translated(make_app: AppFactory) -> None:
    client = TestClient(make_app(languages="en,fr"))
    client.cookies.set("lp_lang", "fr")

    page = client.post("/language", data={"code": "en"})

    assert page.status_code == 400
    assert '<html lang="fr">' in page.text


def test_an_unexpected_error_outside_development_has_a_page_with_no_detail(make_app: AppFactory) -> None:
    app = make_app()
    router = APIRouter()

    @router.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret detail of the book")

    app.include_router(router)

    page = TestClient(app, raise_server_exceptions=False).get("/boom")

    assert page.status_code == 500
    assert "secret detail" not in page.text
    assert '<a class="button" href="/">' in page.text


def test_a_refused_request_that_is_not_an_expired_form_gets_the_generic_page(make_app: AppFactory) -> None:
    client = TestClient(make_app())
    client.cookies.set("lp_csrf", "x")

    page = client.put("/", headers={"RequestVerificationToken": "x"})

    assert page.status_code == 405
    assert "<html" in page.text and 'class="empty__title"' in page.text


def test_a_head_request_gets_the_status_without_a_body(make_app: AppFactory) -> None:
    page = TestClient(make_app()).head("/nothing")

    assert page.status_code == 404
    assert page.content == b""

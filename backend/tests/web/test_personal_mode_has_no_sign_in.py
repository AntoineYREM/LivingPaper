"""Without the mode setting the application stays personal: no sign-in page and no sign-in link."""

from fastapi.testclient import TestClient

from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of


def test_without_the_mode_setting_there_is_no_sign_in_page(client: TestClient) -> None:
    answer = client.get("/sign-in")

    assert answer.status_code == 404


def test_without_the_mode_setting_there_is_no_sign_in_link_on_the_home_page(client: TestClient) -> None:
    page = client.get("/").text

    assert 'href="/sign-in"' not in page
    assert "Sign in" not in text_of(page)
    assert "Sign out" not in text_of(page)


def test_without_the_mode_setting_the_settings_stay_open(client: TestClient) -> None:
    assert client.get("/settings").status_code == 200


def test_an_unknown_mode_stops_the_application(make_app: AppFactory) -> None:
    try:
        make_app(mode="online")
    except ValueError as error:
        assert "MODE" in str(error)
    else:
        raise AssertionError("an unknown MODE was accepted")

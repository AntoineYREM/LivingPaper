from fastapi.testclient import TestClient

from tests.web.conftest import AppFactory


def test_in_development_the_design_page_is_served_with_the_shared_style_sheets(make_app: AppFactory) -> None:
    page = TestClient(make_app(environment="development")).get("/design")

    assert page.status_code == 200
    assert "/css/design.css?v=" in page.text and "/css/components.css?v=" in page.text
    assert page.text.count("<h1") == 1 and '<main id="main">' in page.text
    assert "Skip to the content" in page.text


def test_in_production_the_design_page_does_not_exist(make_app: AppFactory) -> None:
    assert TestClient(make_app()).get("/design").status_code == 404


def form_token(client: TestClient) -> str:
    page = client.get("/").text
    start = page.index('name="__RequestVerificationToken" value="') + len('name="__RequestVerificationToken" value="')
    return page[start : page.index('"', start)]


def test_choosing_a_language_remembers_it_and_goes_back_to_the_page(make_app: AppFactory) -> None:
    client = TestClient(make_app(languages="en,fr"), follow_redirects=False)
    token = form_token(client)

    answer = client.post("/language", data={"code": "fr", "returnUrl": "/examples", "__RequestVerificationToken": token})

    assert answer.status_code == 302
    assert answer.headers["location"] == "/examples"
    assert "lp_lang=fr" in answer.headers["set-cookie"] and "HttpOnly" in answer.headers["set-cookie"]


def test_the_language_switch_never_leads_to_another_site_and_refuses_an_unknown_language(make_app: AppFactory) -> None:
    client = TestClient(make_app(languages="en,fr"), follow_redirects=False)
    token = form_token(client)

    for target in ("//evil.example", "/\\evil.example", "https://evil.example", ""):
        answer = client.post("/language", data={"code": "fr", "returnUrl": target, "__RequestVerificationToken": token})
        assert answer.headers["location"] == "/", target
    unknown = client.post("/language", data={"code": "de", "__RequestVerificationToken": token})
    assert unknown.status_code == 400


def test_by_default_every_page_shows_the_language_switch_with_english_and_french(make_app: AppFactory) -> None:
    page = TestClient(make_app()).get("/").text

    assert 'class="language"' in page
    assert 'value="en" lang="en" aria-label="English" aria-current="true"' in page
    assert 'value="fr" lang="fr" aria-label="Français"' in page


def test_with_english_alone_there_is_no_language_switch(make_app: AppFactory) -> None:
    assert 'class="language"' not in TestClient(make_app(languages="en")).get("/").text


def test_opening_the_language_address_by_hand_goes_home(make_app: AppFactory) -> None:
    answer = TestClient(make_app(), follow_redirects=False).get("/language")

    assert answer.status_code == 302 and answer.headers["location"] == "/"

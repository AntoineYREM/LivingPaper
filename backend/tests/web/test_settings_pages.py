"""The settings page and the page of a provider (the .NET SettingsPageTests and ProviderPageTests), with fake providers."""

import json
from decimal import Decimal
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.application.connections import CatalogModel, ConnectionFailure, ConnectionTestResult, ModelListResult
from livingpaper.application.model_choices import SettingsModelChoices
from livingpaper.application.settings_service import SettingsService
from livingpaper.domain.providers import ModelKind
from tests.llm_fakes import FakeCatalog, FakeTester
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of

KEY = "sk-or-very-secret"
TOKEN_FIELD = "__RequestVerificationToken"
MODELS = ModelListResult(
    [
        CatalogModel("openai/gpt-5-mini", "GPT-5 mini", ModelKind.CHAT, 400_000, Decimal("0.25"), Decimal(2)),
        CatalogModel("meta/llama-small", "Llama small", ModelKind.CHAT, 2_048),
        CatalogModel("baai/bge-m3", "BGE M3", ModelKind.EMBEDDING, 8_192, Decimal("0.01")),
    ]
)


class Site:
    def __init__(self, app: FastAPI, catalog: FakeCatalog, tester: FakeTester) -> None:
        self.app, self.catalog, self.tester = app, catalog, tester
        self.client = TestClient(app, follow_redirects=False)
        page = self.client.get("/settings").text
        start = page.index(f'name="{TOKEN_FIELD}" value="') + len(f'name="{TOKEN_FIELD}" value="')
        self.token = page[start : page.index('"', start)]

    def post(self, address: str, **fields: str) -> str:
        answer = self.client.post(address, data={**fields, TOKEN_FIELD: self.token})
        self.status = answer.status_code
        self.location = answer.headers.get("location")
        return answer.text

    def connect(self) -> str:
        self.post("/settings?handler=Connect", preset="openrouter", apiKey=KEY)
        assert self.status == 302 and self.location is not None
        return self.location.rsplit("/", 1)[1]


def site(make_app: AppFactory, catalog: FakeCatalog | None = None, tester: FakeTester | None = None) -> Site:
    app = make_app()
    catalog, tester = catalog or FakeCatalog(MODELS), tester or FakeTester()
    service = SettingsService(app.state.llm_settings.repository, tester, catalog)
    app.state.llm_settings = service
    app.state.model_choices = SettingsModelChoices(service)
    return Site(app, catalog, tester)


def test_with_no_provider_the_page_invites_to_connect_openrouter(make_app: AppFactory) -> None:
    page = TestClient(make_app()).get("/settings").text

    assert 'id="add-provider"' in page and 'name="preset" value="openrouter"' in page
    assert 'id="add-url"' not in page and 'id="add-key"' in page
    assert '<a href="/settings?add=openrouter#add-provider" aria-current="true">OpenRouter</a>' in page


def test_connecting_a_provider_saves_its_key_encrypted_and_never_writes_it_back(make_app: AppFactory, tmp_path: Path) -> None:
    web = site(make_app)

    provider_id = web.connect()

    assert web.location == f"/settings/providers/{provider_id}"
    stored = (tmp_path / "data" / "settings.json").read_text(encoding="utf-8")
    assert KEY not in stored and json.loads(stored)["schemaVersion"] == 2
    for page in (web.client.get("/settings").text, web.client.get(f"/settings/providers/{provider_id}").text):
        assert KEY not in page
    assert web.catalog.calls == [("https://openrouter.ai/api/v1", KEY)]


def test_a_refused_key_is_said_at_the_top_and_beside_the_field_without_the_key(make_app: AppFactory) -> None:
    web = site(make_app, FakeCatalog(ModelListResult(failure=ConnectionFailure.KEY_REFUSED, http_status=401)))

    page = web.post("/settings?handler=Connect", preset="openrouter", apiKey=KEY)

    assert web.status == 200 and KEY not in page
    text = text_of(page)
    assert "The provider was not added" in text and "The key was refused (HTTP 401)." in text
    assert '<p class="field__error" id="add-key-error">Error: check this key.</p>' in page
    assert 'aria-invalid="true" aria-describedby="add-key-hint add-key-error"' in page
    assert '<a href="#add-key">' in page


def test_a_key_left_empty_is_refused_before_any_call(make_app: AppFactory) -> None:
    web = site(make_app)

    page = web.post("/settings?handler=Connect", preset="openai", apiKey=" ")

    assert web.catalog.calls == [] and 'id="add-key-error"' in page


def test_another_server_keeps_what_was_typed_except_the_key(make_app: AppFactory) -> None:
    web = site(make_app, FakeCatalog(ModelListResult(failure=ConnectionFailure.UNREACHABLE)))

    page = web.post(
        "/settings?handler=Connect", preset="other", name="My server", baseUrl="http://localhost:9/v1", apiKey="typed"
    )

    assert 'value="My server"' in page and 'value="http://localhost:9/v1"' in page and "typed" not in page
    assert 'id="add-url-error"' in page


def test_keeping_a_model_fills_analysis_and_chat_and_says_so(make_app: AppFactory) -> None:
    web = site(make_app)
    provider_id = web.connect()
    address = f"/settings/providers/{provider_id}"

    web.post(f"{address}?handler=Keep", model="openai/gpt-5-mini", q="gpt", kind="chat", free="false", show="1")

    assert web.status == 302 and web.location == f"{address}?q=gpt&kind=chat"
    page = web.client.get(web.location).text
    assert "GPT-5 mini was kept. It now does: book analysis, chat." in text_of(page)
    assert 'aria-pressed="true"' in page
    assert "GPT-5 mini was kept" not in web.client.get(address).text
    settings = text_of(web.client.get("/settings").text)
    assert "GPT-5 mini" in settings and web.app.state.model_choices.chat_available()


def test_the_list_of_a_provider_shows_what_it_says_of_each_model_and_hides_those_too_small(make_app: AppFactory) -> None:
    web = site(make_app)
    page = web.client.get(f"/settings/providers/{web.connect()}?q=GPT").text

    text = text_of(page)
    assert "<mark>GPT</mark>-5 mini" in page
    assert "$0.25 in, $2.00 out, per M tokens" in text and "400k tokens of context" in text
    assert "Llama small" not in text
    all_models = text_of(web.client.get(f"/settings/providers/{web.app.state.llm_settings.get().accounts[0].id}").text)
    assert "BGE M3" in all_models and "Llama small" not in all_models


def test_an_embedding_model_refused_for_vectorization_is_kept_with_a_warning(make_app: AppFactory) -> None:
    refusal = ConnectionTestResult.failed(ConnectionFailure.MODEL_UNKNOWN, 404)
    web = site(make_app, tester=FakeTester(embedding=refusal))
    address = f"/settings/providers/{web.connect()}"

    web.post(f"{address}?handler=Keep", model="baai/bge-m3")
    text = text_of(web.client.get(address).text)

    assert "BGE M3 was kept." in text
    assert "BGE M3 was not chosen for vectorization. The provider cannot turn text into vectors (HTTP 404)" in text


def test_choosing_none_for_the_chat_turns_it_off_and_a_model_too_small_is_refused(make_app: AppFactory) -> None:
    web = site(make_app)
    address = f"/settings/providers/{web.connect()}"
    web.post(f"{address}?handler=Keep", model="openai/gpt-5-mini")

    web.post("/settings?handler=Select", use="chat", model="")

    assert web.location == "/settings"
    assert "Nothing is chosen for chat." in text_of(web.client.get("/settings").text)
    assert not web.app.state.model_choices.chat_available()
    web.post("/settings?handler=Select", use="chat", model="nothing")
    assert web.status == 400


def test_replacing_a_key_that_the_provider_refuses_keeps_the_old_one_and_opens_its_form(make_app: AppFactory) -> None:
    catalog = FakeCatalog(MODELS)
    web = site(make_app, catalog)
    provider_id = web.connect()
    catalog.result = ModelListResult(failure=ConnectionFailure.KEY_REFUSED, http_status=403)

    page = web.post("/settings?handler=Key", id=provider_id, apiKey="sk-wrong")

    assert "sk-wrong" not in page and f'id="key-{provider_id}-error"' in page
    assert '<details class="confirm" open="open">' in page
    assert web.app.state.llm_settings.repository.load().accounts[0].api_key == KEY


def test_deleting_a_provider_deletes_its_models(make_app: AppFactory) -> None:
    web = site(make_app)
    provider_id = web.connect()
    web.post(f"/settings/providers/{provider_id}?handler=Keep", model="openai/gpt-5-mini")

    web.post("/settings?handler=Delete", id=provider_id)

    assert web.location == "/settings"
    assert "OpenRouter was deleted." in text_of(web.client.get("/settings").text)
    assert web.app.state.llm_settings.get().models == []
    web.post("/settings?handler=Delete", id=provider_id)
    assert web.status == 404


def test_a_provider_with_no_list_lets_the_user_type_a_model_tried_before_it_is_kept(make_app: AppFactory) -> None:
    refused = ConnectionTestResult.failed(ConnectionFailure.MODEL_UNKNOWN, 404)
    web = site(make_app, FakeCatalog(ModelListResult(failure=ConnectionFailure.NO_MODEL_LIST)), FakeTester(refused, refused))
    web.post("/settings?handler=Connect", preset="ollama", baseUrl="http://localhost:11434/v1", apiKey="")
    address = web.location or ""

    page = web.client.get(address).text
    assert 'id="typed-model"' in page and 'name="q"' not in page
    refused_page = web.post(f"{address}?handler=Type", model="llama3")
    assert 'value="llama3"' in refused_page and 'id="typed-model-error"' in refused_page


def test_a_broken_settings_file_is_said_and_left_as_it_is(make_app: AppFactory, tmp_path: Path) -> None:
    app = make_app()
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    (data / "settings.json").write_text("{ not json", encoding="utf-8")

    answer = TestClient(app).get("/settings")

    assert answer.status_code == 500 and "The settings file settings.json cannot be used" in text_of(answer.text)
    assert (data / "settings.json").read_text(encoding="utf-8") == "{ not json"
    assert not app.state.model_choices.chat_available()
    provider = TestClient(app, follow_redirects=False).get("/settings/providers/abc")
    assert provider.status_code == 302 and provider.headers["location"] == "/settings"


def test_an_unknown_provider_is_not_found(make_app: AppFactory) -> None:
    assert TestClient(make_app()).get("/settings/providers/abc").status_code == 404


def test_a_page_not_found_under_the_settings_marks_no_page_of_the_menu(make_app: AppFactory) -> None:
    page = TestClient(make_app()).get("/settings/providers/abc").text

    assert 'aria-current="page"' not in page


def test_the_page_says_when_the_passages_of_books_cannot_be_kept(make_app: AppFactory, tmp_path: Path) -> None:
    page = site(make_app)
    page.connect()
    assert "Passages of books cannot be used" not in page.client.get("/settings").text

    rag = page.app.state.passages.path
    rag.parent.mkdir(parents=True, exist_ok=True)
    rag.write_bytes(b"not a database at all" * 100)

    assert "The file rag.db of the data folder cannot be used" in page.client.get("/settings").text
    assert rag.read_bytes() == b"not a database at all" * 100


def test_the_add_page_says_the_text_is_kept_in_passages_once_a_model_vectorizes(make_app: AppFactory) -> None:
    web = site(make_app)
    address = f"/settings/providers/{web.connect()}"
    assert "cut into passages" not in web.client.get("/add").text

    web.post(f"{address}?handler=Keep", model="baai/bge-m3")
    assert "cut into passages" in web.client.get("/add").text

    rag = web.app.state.passages.path
    rag.parent.mkdir(parents=True, exist_ok=True)
    rag.write_bytes(b"not a database at all" * 100)
    assert "cut into passages" not in web.client.get("/add").text

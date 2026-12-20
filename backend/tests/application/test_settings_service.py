"""The settings service with fake providers (the .NET LlmSettingsServiceTests). No test ever reaches a real provider."""

import asyncio
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from livingpaper.application.connections import CatalogModel, ConnectionFailure, ConnectionTestResult, ModelListResult
from livingpaper.application.settings_service import SettingsService
from livingpaper.domain.errors import FieldError
from livingpaper.domain.providers import LlmSettings, ModelKind, ModelUse, ProviderDraft, ProviderErrors
from tests.llm_fakes import LIST, FakeCatalog, FakeTester

KEY = "sk-secret"


def run[T](coroutine: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coroutine)


class MemoryRepository:
    def __init__(self) -> None:
        self.settings = LlmSettings()
        self.saves = 0

    def load(self) -> LlmSettings:
        return LlmSettings.restore(
            list(self.settings.accounts),
            list(self.settings.models),
            self.settings.analysis_model_id,
            self.settings.chat_model_id,
            self.settings.embedding_model_id,
            list(self.settings.unreadable_account_ids),
        )

    def save(self, settings: LlmSettings) -> None:
        self.settings = settings
        self.saves += 1


REFUSED = ConnectionTestResult.failed(ConnectionFailure.MODEL_UNKNOWN, 400)


def service(
    catalog: FakeCatalog | None = None, tester: FakeTester | None = None, now: list[datetime] | None = None
) -> tuple[SettingsService, MemoryRepository, FakeCatalog, FakeTester]:
    repository, catalog, tester = MemoryRepository(), catalog or FakeCatalog(LIST), tester or FakeTester()
    moment = now or [datetime(2026, 12, 10, tzinfo=UTC)]
    return SettingsService(repository, tester, catalog, clock=lambda: moment[0]), repository, catalog, tester


def connect(svc: SettingsService, name: str = "OpenRouter") -> str:
    result = run(svc.connect(ProviderDraft(name, "https://openrouter.ai/api/v1", KEY)))
    assert result.provider is not None, result
    return result.provider.id


def test_connecting_asks_the_list_with_the_key_and_saves_the_provider_without_its_key_in_the_answer() -> None:
    svc, repository, catalog, _ = service()

    result = run(svc.connect(ProviderDraft(" OpenRouter ", "https://openrouter.ai/api/v1", f" {KEY}\n")))

    assert result.succeeded and catalog.calls == [("https://openrouter.ai/api/v1", KEY)]
    assert KEY not in repr(result)
    assert repository.settings.accounts[0].api_key == KEY and repository.settings.models == []


def test_a_provider_that_refuses_the_key_is_not_saved_and_one_with_no_list_is() -> None:
    svc, repository, _, _ = service(FakeCatalog(ModelListResult(failure=ConnectionFailure.KEY_REFUSED, http_status=401)))

    refused = run(svc.connect(ProviderDraft("OpenAI", "https://api.openai.com/v1", KEY)))

    assert (refused.failure, refused.http_status) == (ConnectionFailure.KEY_REFUSED, 401)
    assert repository.saves == 0
    svc, repository, _, _ = service(FakeCatalog(ModelListResult(failure=ConnectionFailure.NO_MODEL_LIST)))
    assert run(svc.connect(ProviderDraft("Mine", "http://localhost:1234/v1", ""))).succeeded


def test_wrong_fields_or_a_taken_name_are_refused_before_any_call() -> None:
    svc, _, catalog, _ = service()
    connect(svc)

    result = run(svc.connect(ProviderDraft("openrouter", "ftp://x", KEY)))

    assert result.errors == [FieldError("name", ProviderErrors.TAKEN), FieldError("baseUrl", ProviderErrors.SCHEME)]
    assert len(catalog.calls) == 1


def test_the_list_is_remembered_for_a_quarter_of_an_hour_unless_a_refresh_is_asked() -> None:
    now = [datetime(2026, 12, 10, tzinfo=UTC)]
    svc, _, catalog, _ = service(now=now)
    account = connect(svc)

    run(svc.get_models(account))
    now[0] += timedelta(minutes=15)
    run(svc.get_models(account))
    assert len(catalog.calls) == 1
    run(svc.get_models(account, refresh=True))
    now[0] += timedelta(minutes=16)
    models = run(svc.get_models(account))
    assert len(catalog.calls) == 3
    assert models is not None and models.models[0].id == "openai/gpt-5-mini"
    assert run(svc.get_models("nobody")) is None


def test_keeping_a_model_copies_the_prices_the_list_gives() -> None:
    catalog = FakeCatalog(
        ModelListResult([CatalogModel("openai/gpt-5-mini", "GPT-5 mini", ModelKind.CHAT, 400_000, Decimal("0.25"), Decimal("2"))])
    )
    svc, repository, _, _ = service(catalog)
    account = connect(svc)

    run(svc.keep(account, "openai/gpt-5-mini"))

    kept = repository.settings.models[0]
    assert (kept.input_price, kept.output_price) == (Decimal("0.25"), Decimal("2"))


def test_keeping_a_chat_model_fills_analysis_and_chat_with_what_the_provider_said_of_it() -> None:
    svc, repository, _, tester = service()
    account = connect(svc)

    result = run(svc.keep(account, "openai/gpt-5-mini"))

    assert result is not None and result.kept is not None and result.kept.display_name == "GPT-5 mini"
    view = svc.get()
    assert view.analysis_model_id == view.chat_model_id == result.kept.id and view.embedding_model_id is None
    assert repository.settings.models[0].context == 400_000 and tester.calls == []


def test_a_model_not_in_the_list_or_kept_twice() -> None:
    svc, repository, _, _ = service()
    account = connect(svc)

    assert run(svc.keep(account, "invented")) == run(svc.keep(account, "also invented"))
    first = run(svc.keep(account, "openai/gpt-5-mini"))
    again = run(svc.keep(account, "openai/gpt-5-mini"))
    assert first is not None and again is not None and first.kept == again.kept
    assert len(repository.settings.models) == 1


def test_an_embedding_model_is_tried_before_it_fills_vectorization_and_is_kept_unchosen_when_it_fails() -> None:
    failing = ConnectionTestResult.failed(ConnectionFailure.PROVIDER_ERROR, 500)
    svc, repository, _, tester = service(tester=FakeTester(embedding=failing))
    account = connect(svc)

    result = run(svc.keep(account, "bge-m3"))

    assert result is not None and result.succeeded and result.connection == failing
    assert tester.calls == ["embedding bge-m3"] and repository.settings.embedding_model_id is None


def test_a_model_of_unknown_kind_that_refuses_to_chat_and_vectorizes_fills_vectorization_alone() -> None:
    svc, repository, _, _ = service(tester=FakeTester(chat=REFUSED))
    account = connect(svc)

    run(svc.keep(account, "mystery"))

    assert repository.settings.models[0].kind == ModelKind.EMBEDDING
    assert (repository.settings.analysis_model_id, repository.settings.embedding_model_id) == (
        None,
        repository.settings.models[0].id,
    )


def test_a_slow_model_is_never_taken_for_an_embedding_model() -> None:
    slow = ConnectionTestResult.failed(ConnectionFailure.UNREACHABLE)
    svc, repository, _, _ = service(tester=FakeTester(chat=slow))

    run(svc.keep(connect(svc), "mystery"))

    assert repository.settings.models[0].kind == ModelKind.UNKNOWN
    assert repository.settings.chat_model_id == repository.settings.models[0].id


def test_a_typed_model_of_a_provider_with_no_list_is_tried_and_kept_only_if_it_answers() -> None:
    no_list = FakeCatalog(ModelListResult(failure=ConnectionFailure.NO_MODEL_LIST))
    svc, repository, _, _ = service(no_list, FakeTester(chat=REFUSED, embedding=REFUSED))
    account = connect(svc, "Mine")

    refused = run(svc.keep_typed(account, "llama"))
    empty = run(svc.keep_typed(account, " "))

    assert refused is not None and refused.connection == REFUSED and repository.settings.models == []
    assert empty is not None and empty.errors == [FieldError("model", ProviderErrors.REQUIRED)]
    svc, repository, _, _ = service(no_list, FakeTester(chat=REFUSED))
    kept = run(svc.keep_typed(connect(svc, "Mine"), "nomic-embed"))
    assert kept is not None and kept.succeeded and repository.settings.models[0].kind == ModelKind.EMBEDDING


def test_choosing_a_model_too_small_for_a_use_is_refused_and_none_disables_the_use() -> None:
    svc, _, _, _ = service()
    account = connect(svc)
    run(svc.keep(account, "openai/gpt-5-mini"))
    tiny = run(svc.keep(account, "tiny"))
    assert tiny is not None and tiny.kept is not None

    assert not run(svc.select(ModelUse.CHAT, tiny.kept.id))
    assert run(svc.select(ModelUse.ANALYSIS, None))
    assert not svc.get().is_analysis_enabled and svc.analysis_provider() is None
    chat = svc.chat_provider()
    assert chat is not None and chat.api_key == KEY


def test_choosing_a_model_for_vectorization_tries_it_first() -> None:
    svc, repository, _, _ = service(tester=FakeTester(embedding=REFUSED))
    account = connect(svc)
    chat_only = run(svc.keep(account, "openai/gpt-5-mini"))
    kept = run(svc.keep(account, "mystery"))
    assert chat_only is not None and chat_only.kept is not None and kept is not None and kept.kept is not None

    assert run(svc.select_for_embedding(chat_only.kept.id)) is None
    assert run(svc.select_for_embedding(kept.kept.id)) == REFUSED
    assert repository.settings.embedding_model_id is None
    assert run(svc.select_for_embedding("nothing")) is None
    assert run(svc.select_for_embedding(None)) == ConnectionTestResult.ok()


def test_replacing_a_key_saves_it_only_once_the_provider_accepts_it() -> None:
    catalog = FakeCatalog(LIST)
    svc, repository, _, _ = service(catalog)
    account = connect(svc)
    catalog.result = ModelListResult(failure=ConnectionFailure.KEY_REFUSED, http_status=401)

    refused = run(svc.replace_key(account, "sk-wrong"))
    assert refused is not None and refused.failure == ConnectionFailure.KEY_REFUSED
    assert repository.settings.accounts[0].api_key == KEY

    catalog.result = LIST
    accepted = run(svc.replace_key(account, "sk-new"))
    assert accepted is not None and accepted.succeeded and repository.settings.accounts[0].api_key == "sk-new"
    assert run(svc.replace_key("nobody", "x")) is None


def test_deleting_a_provider_deletes_its_models_and_forgets_its_list() -> None:
    svc, repository, _, _ = service()
    account = connect(svc)
    run(svc.keep(account, "openai/gpt-5-mini"))

    assert run(svc.delete_provider(account))
    assert repository.settings.accounts == [] and repository.settings.models == []
    assert not run(svc.delete_provider(account))


@pytest.mark.parametrize("model_id", ["nothing"])
def test_dropping_an_unknown_model_changes_nothing(model_id: str) -> None:
    svc, repository, _, _ = service()

    assert not run(svc.drop(model_id))
    assert repository.saves == 0

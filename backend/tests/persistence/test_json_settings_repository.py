"""data/settings.json (the .NET JsonLlmSettingsRepositoryTests and LlmSettingsMigrationTests)."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from livingpaper.application.settings import SettingsFileError
from livingpaper.domain.providers import KeptModel, LlmSettings, ModelKind, ModelUse, ProviderAccount
from livingpaper.persistence.json_settings_repository import BACKUP_FILE_NAME, FILE_NAME, JsonSettingsRepository

KEY = "sk-the-real-secret"
OTHER_KEY = "sk-another-secret"
ID_A, ID_B, ID_C = "a" * 32, "b" * 32, "c" * 32
ROUTER = "https://openrouter.ai/api/v1"


class ReversingProtector:
    """Reversible and visibly not the key. A text starting with "lost:" is one whose encryption key is gone."""

    def protect(self, secret: str) -> str:
        return "enc:" + secret[::-1]

    def unprotect(self, protected_text: str) -> str | None:
        return protected_text[4:][::-1] if protected_text.startswith("enc:") else None


@pytest.fixture
def repository(tmp_path: Path) -> JsonSettingsRepository:
    return JsonSettingsRepository(tmp_path / "data", ReversingProtector())


def write(repository: JsonSettingsRepository, document: object) -> None:
    repository.path.parent.mkdir(parents=True, exist_ok=True)
    repository.path.write_text(json.dumps(document), encoding="utf-8")


def sample() -> LlmSettings:
    settings = LlmSettings()
    settings.add_account(ProviderAccount(ID_A, "OpenRouter", ROUTER, KEY))
    settings.add_account(ProviderAccount(ID_B, "Ollama locale é", "http://localhost:11434/v1", ""))
    settings.keep(
        KeptModel(
            ID_C,
            ID_A,
            "openai/gpt-5-mini",
            label="GPT-5 mini",
            kind=ModelKind.CHAT,
            context=400_000,
            input_price=Decimal("0.25"),
            output_price=Decimal("2"),
        )
    )
    settings.keep(KeptModel("d" * 32, ID_B, "bge-m3", kind=ModelKind.EMBEDDING, context=8192))
    return settings


def test_nothing_saved_gives_empty_settings(repository: JsonSettingsRepository) -> None:
    settings = repository.load()

    assert settings.accounts == [] and settings.models == []


def test_save_then_load_gives_back_the_providers_the_models_the_choices_and_the_keys(repository: JsonSettingsRepository) -> None:
    repository.save(sample())

    settings = repository.load()

    assert [(a.id, a.name, a.api_key) for a in settings.accounts] == [(ID_A, "OpenRouter", KEY), (ID_B, "Ollama locale é", "")]
    assert settings.models == sample().models
    assert (settings.analysis_model_id, settings.chat_model_id, settings.embedding_model_id) == (ID_C, ID_C, "d" * 32)


def test_the_file_holds_no_key_in_clear_only_the_documented_fields_and_keeps_accents(repository: JsonSettingsRepository) -> None:
    repository.save(sample())
    text = repository.path.read_text(encoding="utf-8")
    document = json.loads(text)

    assert KEY not in text and "enc:" in text
    assert "Ollama locale é" in text and text.startswith("{\n  ")
    assert list(document) == ["schemaVersion", "providers", "models", "analysisModelId", "chatModelId", "embeddingModelId"]
    assert document["schemaVersion"] == 2
    assert "protectedApiKey" not in document["providers"][1]
    assert document["models"][0] == {
        "id": ID_C,
        "providerId": ID_A,
        "model": "openai/gpt-5-mini",
        "label": "GPT-5 mini",
        "kind": "chat",
        "context": 400000,
        "inputPrice": 0.25,
        "outputPrice": 2,
    }
    assert not list(repository.path.parent.glob("*.tmp"))


def test_no_choice_is_written_when_nothing_is_chosen(repository: JsonSettingsRepository) -> None:
    settings = sample()
    for use in ModelUse:
        settings.select(use, None)
    repository.save(settings)

    assert "ModelId" not in repository.path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        ("{ not json", "not valid JSON (line 1"),
        ("null", "the file is empty"),
        ('{"schemaVersion": 9}', "unsupported schemaVersion 9"),
        ('{"providers": []}', "unsupported schemaVersion 0"),
        ('{"schemaVersion": 2, "providers": "x"}', "wrong type"),
        ('{"schemaVersion": 2, "providers": [{"id": "OpenAI", "name": "x", "baseUrl": "https://a.b"}]}', "provider 1: the id"),
        (
            '{"schemaVersion": 2, "providers": [{"id": "' + ID_A + '", "name": "x", "baseUrl": "ftp://user:' + KEY + '@a"}]}',
            "provider 1: baseUrl (scheme)",
        ),
        ('{"schemaVersion": 2, "models": [{"id": "' + ID_C + '", "providerId": "x"}]}', "model 1: model is missing"),
        ('{"schemaVersion": 2, "models": [{"id": "' + ID_C + '", "model": "m", "kind": "image"}]}', "model 1: kind is not valid"),
        ('{"schemaVersion": 2, "models": [{"id": "' + ID_C + '", "model": "m", "context": -1}]}', "context or price"),
        ('{"schemaVersion": 2, "models": [{"id": "' + ID_C + '", "model": "m", "providerId": "' + ID_A + '"}]}', "no provider"),
    ],
)
def test_a_file_that_cannot_be_used_is_a_clear_error_that_never_shows_a_value(
    repository: JsonSettingsRepository, content: str, problem: str
) -> None:
    repository.path.parent.mkdir(parents=True)
    repository.path.write_text(content, encoding="utf-8")

    with pytest.raises(SettingsFileError) as raised:
        repository.load()

    assert problem in str(raised.value)
    assert str(raised.value).startswith(f"{FILE_NAME}: ")
    assert KEY not in str(raised.value)
    assert repository.path.read_text(encoding="utf-8") == content


def test_two_providers_with_the_same_name_or_too_large_a_file_are_refused(repository: JsonSettingsRepository) -> None:
    entry = {"name": "OpenAI", "baseUrl": "https://api.openai.com/v1"}
    write(repository, {"schemaVersion": 2, "providers": [{"id": ID_A, **entry}, {"id": ID_B, **entry}]})
    with pytest.raises(SettingsFileError, match="same name"):
        repository.load()

    repository.path.write_bytes(b" " * 1_048_577)
    with pytest.raises(SettingsFileError, match="too large"):
        repository.load()


def test_unknown_fields_are_ignored_a_missing_choice_dropped_and_an_empty_protected_key_is_no_key(
    repository: JsonSettingsRepository,
) -> None:
    write(
        repository,
        {
            "schemaVersion": 2,
            "later": True,
            "providers": [{"id": ID_A, "name": "OpenAI", "baseUrl": "https://api.openai.com/v1", "protectedApiKey": ""}],
            "models": [{"id": ID_C, "providerId": ID_A, "model": "gpt-5"}],
            "analysisModelId": ID_C,
            "chatModelId": ID_B,
        },
    )

    settings = repository.load()

    assert settings.accounts[0].api_key == ""
    assert (settings.analysis_model_id, settings.chat_model_id) == (ID_C, None)
    assert settings.unreadable_account_ids == set()


def test_a_key_that_cannot_be_read_is_flagged_and_kept_as_it_was_when_something_else_changes(
    repository: JsonSettingsRepository,
) -> None:
    write(
        repository,
        {
            "schemaVersion": 2,
            "providers": [
                {"id": ID_A, "name": "OpenAI", "baseUrl": "https://api.openai.com/v1", "protectedApiKey": "CfDJ8-dotnet"}
            ],
            "models": [{"id": ID_C, "providerId": ID_A, "model": "gpt-5"}],
            "analysisModelId": ID_C,
        },
    )
    settings = repository.load()
    assert settings.unreadable_account_ids == {ID_A} and not settings.is_analysis_enabled

    settings.select(ModelUse.CHAT, ID_C)
    repository.save(settings)

    assert json.loads(repository.path.read_text(encoding="utf-8"))["providers"][0]["protectedApiKey"] == "CfDJ8-dotnet"
    settings.replace_key(ID_A, KEY)
    repository.save(settings)
    assert repository.load().is_analysis_enabled


# ---- Version 1 (until 0.7.0) ----


def v1_entry(entry_id: str, name: str, base_url: str, model: str, key: str | None) -> dict[str, str]:
    entry = {"id": entry_id, "name": name, "baseUrl": base_url, "model": model}
    if key is not None:
        entry["protectedApiKey"] = ReversingProtector().protect(key)
    return entry


def test_models_with_the_same_address_and_key_come_under_one_provider_and_the_choices_are_kept(
    repository: JsonSettingsRepository,
) -> None:
    write(
        repository,
        {
            "schemaVersion": 1,
            "providers": [
                v1_entry(ID_A, "My reader", ROUTER, "deepseek/deepseek-v4.1-flash", KEY),
                v1_entry(ID_B, "My talker", ROUTER + "/", "openai/gpt-5-mini", KEY),
            ],
            "analysisProviderId": ID_A,
            "chatProviderId": ID_B,
        },
    )
    before = repository.path.read_bytes()

    settings = repository.load()

    [account] = settings.accounts
    assert (account.id, account.name, account.base_url, account.api_key) == (ID_A, "OpenRouter", ROUTER, KEY)
    assert [(m.id, m.account_id, m.model) for m in settings.models] == [
        (ID_A, ID_A, "deepseek/deepseek-v4.1-flash"),
        (ID_B, ID_A, "openai/gpt-5-mini"),
    ]
    assert settings.chat_provider is not None and settings.chat_provider.model == "openai/gpt-5-mini"
    assert repository.path.read_bytes() == before


def test_different_keys_stay_apart_with_different_names_and_the_vectorizing_model_is_an_embedding_one(
    repository: JsonSettingsRepository,
) -> None:
    write(
        repository,
        {
            "schemaVersion": 1,
            "providers": [
                v1_entry(ID_A, "One", ROUTER, "a", KEY),
                v1_entry(ID_B, "Two", ROUTER, "b", OTHER_KEY),
            ],
            "analysisProviderId": ID_A,
            "chatProviderId": ID_A,
            "embeddingProviderId": ID_B,
        },
    )

    settings = repository.load()

    assert [a.name for a in settings.accounts] == ["OpenRouter", "OpenRouter 2"]
    assert [m.kind for m in settings.models] == [ModelKind.UNKNOWN, ModelKind.EMBEDDING]


def test_the_first_save_copies_a_file_of_version_1_and_the_copy_goes_once_it_holds_a_key_the_user_no_longer_has(
    repository: JsonSettingsRepository,
) -> None:
    write(repository, {"schemaVersion": 1, "providers": [v1_entry(ID_A, "One", ROUTER, "a", KEY)]})
    old = repository.path.read_bytes()
    settings = repository.load()

    repository.save(settings)
    backup = repository.path.parent / BACKUP_FILE_NAME
    assert backup.read_bytes() == old
    assert json.loads(repository.path.read_text(encoding="utf-8"))["schemaVersion"] == 2

    repository.save(settings)
    assert backup.is_file()
    settings.replace_key(ID_A, OTHER_KEY)
    repository.save(settings)
    assert not backup.exists()

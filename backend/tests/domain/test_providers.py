"""The settings domain (the .NET LlmProviderValidatorTests, LlmSettingsTests and LlmSettingsAccountsTests)."""

import pytest

from livingpaper.domain.errors import FieldError
from livingpaper.domain.providers import (
    KeptModel,
    LlmProvider,
    LlmSettings,
    ModelKind,
    ModelUse,
    ProviderAccount,
    ProviderDraft,
    ProviderErrors,
    SettingsRuleError,
    fits,
    validate_provider,
)

KEY = "sk-secret-key"


def draft(**changes: str | None) -> ProviderDraft:
    values: dict[str, str | None] = {"name": "OpenAI", "base_url": "https://api.openai.com/v1", "api_key": KEY, "model": "gpt-5"}
    values.update(changes)
    return ProviderDraft(**values)


def errors_of(value: ProviderDraft, existing: list[str] | None = None) -> list[FieldError]:
    return validate_provider(value, existing or [])


def test_a_valid_draft_has_no_error_and_an_empty_key_is_accepted_for_local_servers() -> None:
    assert errors_of(draft()) == []
    assert errors_of(draft(api_key="")) == []


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:1234/v1",
        "http://192.168.1.20:8080/v1",
        "http://host.docker.internal:11434/v1",
        "https://api.openai.com/v1/",
        "  https://api.openai.com/v1  ",
    ],
)
def test_private_and_public_http_addresses_are_accepted(url: str) -> None:
    assert errors_of(draft(base_url=url)) == []


@pytest.mark.parametrize(
    ("url", "code"),
    [
        (None, ProviderErrors.REQUIRED),
        ("   ", ProviderErrors.REQUIRED),
        ("not a url", ProviderErrors.INVALID),
        ("api.openai.com/v1", ProviderErrors.INVALID),
        ("/v1", ProviderErrors.INVALID),
        ("http://", ProviderErrors.INVALID),
        ("https:///v1", ProviderErrors.INVALID),
        ("http://host:99999/v1", ProviderErrors.INVALID),
        ("ftp://example.com/v1", ProviderErrors.SCHEME),
        ("file:///etc/passwd", ProviderErrors.SCHEME),
        ("javascript:alert(1)", ProviderErrors.SCHEME),
        ("ws://example.com/v1", ProviderErrors.SCHEME),
        ("https://user:password@example.com/v1", ProviderErrors.CREDENTIALS),
        ("https://user@example.com/v1", ProviderErrors.CREDENTIALS),
        ("https://example.com/v1?api-key=secret", ProviderErrors.QUERY_OR_FRAGMENT),
        ("https://example.com/v1#frag", ProviderErrors.QUERY_OR_FRAGMENT),
        ("https://example.com/" + "v" * 2048, ProviderErrors.TOO_LONG),
    ],
)
def test_the_base_url_must_be_an_absolute_http_address_without_credentials_query_or_fragment(url: str | None, code: str) -> None:
    assert errors_of(draft(base_url=url)) == [FieldError("baseUrl", code)]


@pytest.mark.parametrize(
    ("name", "existing", "code"),
    [
        (None, [], ProviderErrors.REQUIRED),
        ("  ", [], ProviderErrors.REQUIRED),
        ("x" * 101, [], ProviderErrors.TOO_LONG),
        ("Open\nAI", [], ProviderErrors.INVALID_CHARACTERS),
        ("Open\u0000AI", [], ProviderErrors.INVALID_CHARACTERS),
        ("openai", ["OpenAI"], ProviderErrors.TAKEN),
        ("  OPENAI ", ["OpenAI "], ProviderErrors.TAKEN),
    ],
)
def test_the_name_is_required_short_plain_and_not_taken(name: str | None, existing: list[str], code: str) -> None:
    assert errors_of(draft(name=name), existing) == [FieldError("name", code)]


def test_a_name_that_resembles_another_one_is_accepted() -> None:
    assert errors_of(draft(name="OpenAI 2"), ["OpenAI"]) == []


@pytest.mark.parametrize(
    ("key", "code"), [("k" * 501, ProviderErrors.TOO_LONG), ("sk-abc\r\nX-Injected: 1", "invalid_characters")]
)
def test_the_key_is_short_and_cannot_break_a_header(key: str, code: str) -> None:
    assert errors_of(draft(api_key=key)) == [FieldError("apiKey", code)]


def test_every_field_in_error_is_reported_in_the_order_of_the_form_and_never_with_what_was_typed() -> None:
    errors = errors_of(ProviderDraft(name="", base_url="ftp://user:pw@x", api_key="a\nb" + KEY, model=""))

    assert [error.field for error in errors] == ["name", "baseUrl", "apiKey", "model"]
    assert KEY not in repr(errors)
    assert validate_provider(ProviderDraft(name="", base_url="", model=""), [], include_model=False)[-1].field == "baseUrl"


def test_nothing_prints_a_key_or_an_address() -> None:
    printed = repr(
        [
            draft(base_url="https://user:pw@example.com"),
            ProviderAccount("a", "OpenAI", "https://user:pw@example.com", KEY),
            LlmProvider("m", "OpenAI", "https://user:pw@example.com", KEY, "gpt-5"),
        ]
    )

    assert KEY not in printed and "pw@" not in printed
    assert "OpenAI" in printed


# ---- The settings ----


def account(account_id: str = "openai", name: str = "OpenAI") -> ProviderAccount:
    return ProviderAccount(account_id, name, "https://api.openai.com/v1", KEY)


def model(
    model_id: str, kind: ModelKind = ModelKind.UNKNOWN, context: int | None = None, account_id: str = "openai"
) -> KeptModel:
    return KeptModel(model_id, account_id, f"name-{model_id}", kind=kind, context=context)


def settings_with(*models: KeptModel) -> LlmSettings:
    settings = LlmSettings()
    settings.add_account(account())
    for kept in models:
        settings.keep(kept)
    return settings


def test_new_settings_have_nothing_enabled() -> None:
    settings = LlmSettings()

    assert not settings.is_analysis_enabled and not settings.is_chat_enabled and not settings.is_embedding_enabled
    assert settings.has_empty_choice


def test_a_kept_model_is_called_with_the_address_and_key_of_its_provider() -> None:
    settings = settings_with(model("m1"))

    assert settings.providers == [LlmProvider("m1", "OpenAI", "https://api.openai.com/v1", KEY, "name-m1")]
    assert settings.analysis_provider == settings.chat_provider == settings.providers[0]
    assert settings.embedding_model_id is None


@pytest.mark.parametrize(
    ("context", "analysis", "chat"), [(None, True, True), (128_000, True, True), (32_000, False, True), (4_096, False, False)]
)
def test_a_chat_model_fills_the_empty_uses_its_context_allows(context: int | None, analysis: bool, chat: bool) -> None:
    settings = settings_with(model("m1", ModelKind.CHAT, context))

    assert (settings.analysis_model_id == "m1", settings.chat_model_id == "m1") == (analysis, chat)


def test_an_embedding_model_fills_vectorization_alone_and_a_choice_made_is_never_replaced() -> None:
    settings = settings_with(model("e1", ModelKind.EMBEDDING), model("m1"), model("m2"), model("e2", ModelKind.EMBEDDING))

    assert (settings.analysis_model_id, settings.chat_model_id, settings.embedding_model_id) == ("m1", "m1", "e1")
    assert not settings.has_empty_choice


@pytest.mark.parametrize(
    ("kind", "context", "expected"),
    [
        (ModelKind.UNKNOWN, None, (True, True, True)),
        (ModelKind.CHAT, None, (True, True, False)),
        (ModelKind.EMBEDDING, None, (False, False, True)),
        (ModelKind.UNKNOWN, 8_192, (False, True, True)),
        (ModelKind.EMBEDDING, 512, (False, False, False)),
    ],
)
def test_a_model_fits_a_use_by_its_kind_and_its_context(kind: ModelKind, context: int | None, expected: tuple[bool, ...]) -> None:
    assert tuple(fits(kind, context, use) for use in (ModelUse.ANALYSIS, ModelUse.CHAT, ModelUse.EMBEDDING)) == expected


def test_the_same_model_twice_a_model_with_no_provider_or_two_providers_with_one_name_are_refused() -> None:
    settings = settings_with(model("m1"))

    with pytest.raises(SettingsRuleError):
        settings.keep(KeptModel("m2", "openai", "name-m1"))
    with pytest.raises(SettingsRuleError):
        settings.keep(model("m3", account_id="nobody"))
    with pytest.raises(SettingsRuleError):
        settings.add_account(account("other", " openai "))


def test_there_cannot_be_more_than_twenty_providers() -> None:
    settings = LlmSettings()
    for index in range(20):
        settings.add_account(account(f"a{index}", f"Provider {index}"))

    with pytest.raises(SettingsRuleError):
        settings.add_account(account("a20", "Provider 20"))


def test_selecting_a_model_or_nothing_and_an_unknown_model_is_refused() -> None:
    settings = settings_with(model("m1"), model("m2"))

    settings.select(ModelUse.CHAT, "m2")
    settings.select(ModelUse.ANALYSIS, None)
    with pytest.raises(ValueError, match="no such model"):
        settings.select(ModelUse.EMBEDDING, "nothing")

    assert (settings.analysis_model_id, settings.chat_model_id, settings.embedding_model_id) == (None, "m2", None)
    assert not settings.is_analysis_enabled


def test_removing_a_model_keeps_its_provider_and_empties_the_uses_that_chose_it() -> None:
    settings = settings_with(model("m1"))

    assert settings.remove_model("m1")
    assert not settings.remove_model("m1")
    assert settings.accounts and (settings.analysis_model_id, settings.chat_model_id) == (None, None)
    settings.keep(model("m1"))
    assert settings.analysis_model_id == "m1"


def test_deleting_a_provider_deletes_its_models_and_leaves_the_others() -> None:
    settings = settings_with(model("m1"))
    settings.add_account(account("local", "Ollama"))
    settings.keep(model("m2", account_id="local"))
    settings.select(ModelUse.CHAT, "m2")

    assert settings.remove_account("openai")
    assert [kept.id for kept in settings.models] == ["m2"]
    assert (settings.analysis_model_id, settings.chat_model_id) == (None, "m2")


def test_a_provider_whose_key_cannot_be_read_is_unusable_until_its_key_is_replaced() -> None:
    settings = LlmSettings.restore([account()], [model("m1")], "m1", "m1", "nothing", ["openai", "unknown"])

    assert settings.unreadable_account_ids == {"openai"}
    assert settings.embedding_model_id is None
    assert not settings.is_analysis_enabled and settings.unreadable_key_model_ids == ["m1"]
    assert settings.replace_key("openai", "sk-new")
    assert settings.is_analysis_enabled and settings.chat_provider is not None and settings.chat_provider.api_key == "sk-new"


def test_restore_selects_nothing_by_itself_and_refuses_broken_storage() -> None:
    settings = LlmSettings.restore([account()], [model("m1")], None, None, None)

    assert (settings.analysis_model_id, settings.chat_model_id) == (None, None)
    with pytest.raises(ValueError, match="same id"):
        LlmSettings.restore([account(), account()], [], None, None, None)
    with pytest.raises(ValueError, match="no provider"):
        LlmSettings.restore([], [model("m1")], None, None, None)

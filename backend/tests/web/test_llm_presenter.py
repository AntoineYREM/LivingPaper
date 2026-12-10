from decimal import Decimal

from livingpaper.application.connections import ConnectionFailure, ConnectionTestResult
from livingpaper.domain.errors import FieldError
from livingpaper.domain.providers import ModelKind, ProviderErrors
from livingpaper.web.config import Settings
from livingpaper.web.llm_presenter import abilities, context_size, embedding_failure, field_problem, highlight, price
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.localizer import Localizer

t = Localizer(TranslationCatalog.load(Settings().translations_directory), "en")


def test_prices_are_per_million_tokens_with_three_decimals_only_when_very_small() -> None:
    assert price(t, ModelKind.CHAT, Decimal("0.25"), Decimal(2)) == "$0.25 in, $2.00 out, per M tokens"
    assert price(t, ModelKind.EMBEDDING, Decimal("0.005"), None).startswith("$0.005")
    assert price(t, ModelKind.EMBEDDING, Decimal("0.0200"), None).startswith("$0.02")
    assert price(t, ModelKind.CHAT, Decimal(0), Decimal(0)) == t("provider.price.free")
    assert price(t, ModelKind.CHAT, None, None) == t("provider.price.none")


def test_a_context_is_told_in_tokens_thousands_or_millions() -> None:
    assert context_size(t, 400_000) == "400k tokens of context"
    assert context_size(t, 1_048_576) == t("provider.context.millions", value="1")
    assert context_size(t, 1_500_000) == t("provider.context.millions", value="1.5")
    assert context_size(t, 512) == t("provider.context.tokens", value=512)
    assert context_size(t, None) == t("provider.context.none")


def test_what_a_model_can_do_depends_on_its_kind_and_context() -> None:
    assert abilities(t, ModelKind.CHAT, 400_000) == t("provider.model.chatAndAnalysis")
    assert abilities(t, ModelKind.CHAT, 32_000) == t("provider.model.chatOnly")
    assert abilities(t, ModelKind.UNKNOWN, None) == t("provider.model.unknown")


def test_the_words_found_are_marked_and_everything_else_is_escaped() -> None:
    assert str(highlight("<b>GPT</b>-5 gpt", "gpt")) == "&lt;b&gt;<mark>GPT</mark>&lt;/b&gt;-5 <mark>gpt</mark>"
    assert str(highlight("a.b", ".")) == "a<mark>.</mark>b"
    assert str(highlight("<i>", "")) == "&lt;i&gt;"


def test_a_refusal_of_an_embedding_model_that_is_not_about_the_key_says_it_cannot_vectorize() -> None:
    refused = ConnectionTestResult.failed(ConnectionFailure.MODEL_UNKNOWN, 400)
    key = ConnectionTestResult.failed(ConnectionFailure.KEY_REFUSED, 401)

    assert embedding_failure(t, refused) == t("settings.failure.cannotVectorize", status=400)
    assert embedding_failure(t, key) == t("settings.failure.keyRefused", status=401)
    assert "500" in field_problem(t, FieldError("apiKey", ProviderErrors.TOO_LONG))

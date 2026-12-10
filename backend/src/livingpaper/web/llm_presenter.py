"""What the settings pages say of providers and models, in the words of the translation files (LlmPresenter in .NET)."""

import re
from decimal import ROUND_HALF_UP, Decimal

from markupsafe import Markup, escape

from livingpaper.application.connections import ConnectionFailure, ConnectionTestResult
from livingpaper.domain.errors import FieldError
from livingpaper.domain.limits import ProviderLimits
from livingpaper.domain.providers import ModelKind, ModelUse, ProviderErrors, fits
from livingpaper.web.localization.localizer import Localizer

USE_KEYS = {
    ModelUse.ANALYSIS: "settings.use.analysis",
    ModelUse.CHAT: "settings.use.chat",
    ModelUse.EMBEDDING: "settings.use.embedding",
}


def use_name(t: Localizer, use: ModelUse) -> str:
    return t(USE_KEYS[use])


def abilities(t: Localizer, kind: ModelKind, context: int | None) -> str:
    """What a model of a list can do."""
    if kind == ModelKind.EMBEDDING:
        return t("provider.model.embedding")
    if kind == ModelKind.CHAT:
        return t("provider.model.chatAndAnalysis" if fits(kind, context, ModelUse.ANALYSIS) else "provider.model.chatOnly")
    return t("provider.model.unknown")


def context_size(t: Localizer, context: int | None) -> str:
    if context is None:
        return t("provider.context.none")
    if context >= 1_000_000:
        millions = (Decimal(context) / 1_000_000).quantize(Decimal("0.1"), ROUND_HALF_UP)
        return t("provider.context.millions", value=_plain(millions))
    if context >= 1_000:
        return t("provider.context.thousands", value=context // 1_000)
    return t("provider.context.tokens", value=context)


def price(t: Localizer, kind: ModelKind, input_price: Decimal | None, output_price: Decimal | None) -> str:
    """Prices are in dollars for a million tokens, as providers give them."""
    if input_price is None:
        return t("provider.price.none")
    if input_price == 0 and (output_price or 0) == 0:
        return t("provider.price.free")
    if kind == ModelKind.EMBEDDING or output_price is None:
        return t("provider.price.single", input=_money(input_price))
    return t("provider.price.both", input=_money(input_price), output=_money(output_price))


def highlight(text: str, query: str | None) -> Markup:
    """The text, escaped, with the words of the search marked."""
    words = [word.strip() for word in (query or "").split(" ") if word.strip()]
    if not words:
        return escape(text)
    # Split on a captured pattern: the odd pieces are the words found. The words are escaped, so the pattern is plain text.
    pieces = re.split("(" + "|".join(re.escape(word) for word in words) + ")", text, flags=re.IGNORECASE)
    return Markup("").join(
        Markup("<mark>{}</mark>").format(piece) if index % 2 else escape(piece) for index, piece in enumerate(pieces)
    )


def failure_text(t: Localizer, failure: ConnectionFailure | None, status: int | None, detail: str | None = None) -> str:
    """Why a provider or a model was refused, or could not be reached."""
    if failure == ConnectionFailure.UNREACHABLE:
        return t("settings.failure.unreachable")
    if failure == ConnectionFailure.KEY_REFUSED:
        return t("settings.failure.keyRefused", status=status)
    if failure == ConnectionFailure.MODEL_UNKNOWN:
        return t("settings.failure.modelUnknown", status=status)
    if failure == ConnectionFailure.PROVIDER_ERROR:
        return t("settings.failure.providerError", status=status)
    if failure == ConnectionFailure.PROMPT_FILE:
        return t("settings.failure.promptFile", detail=detail)
    if failure == ConnectionFailure.NO_MODEL_LIST:
        return t("settings.failure.noModelList")
    return t("settings.failure.invalidResponse")


def embedding_failure(t: Localizer, result: ConnectionTestResult) -> str:
    """For an embedding model, a refusal that is not about the key (400, 404, or 501 with Ollama) means a model that cannot
    vectorize: "try again later" would mislead."""
    if result.is_refusal and result.failure != ConnectionFailure.KEY_REFUSED:
        return t("settings.failure.cannotVectorize", status=result.http_status)
    return failure_text(t, result.failure, result.http_status, result.detail)


_FIELD_PROBLEMS = {
    ProviderErrors.REQUIRED: "settings.error.required",
    ProviderErrors.INVALID_CHARACTERS: "settings.error.invalid_characters",
    ProviderErrors.TAKEN: "settings.error.taken",
    ProviderErrors.SCHEME: "settings.error.scheme",
    ProviderErrors.CREDENTIALS: "settings.error.credentials",
    ProviderErrors.QUERY_OR_FRAGMENT: "settings.error.query_or_fragment",
    ProviderErrors.NOT_IN_LIST: "settings.error.not_in_list",
}
_MAX_LENGTHS = {"name": ProviderLimits.NAME, "baseUrl": ProviderLimits.BASE_URL, "apiKey": ProviderLimits.API_KEY}


def field_problem(t: Localizer, error: FieldError) -> str:
    if error.code == ProviderErrors.TOO_LONG:
        return t("settings.error.too_long", max=_MAX_LENGTHS.get(error.field, ProviderLimits.MODEL))
    return t(_FIELD_PROBLEMS.get(error.code, "settings.error.invalid"))


def _money(value: Decimal) -> str:
    """Two decimals, three for the very small prices of embedding models (0.### in .NET: no trailing zero)."""
    if 0 < value < Decimal("0.01"):
        return "$" + _plain(value.quantize(Decimal("0.001"), ROUND_HALF_UP))
    return "$" + str(value.quantize(Decimal("0.01"), ROUND_HALF_UP))


def _plain(value: Decimal) -> str:
    """Without trailing zeros, and without a lone point: 0.020 -> 0.02, 2.0 -> 2."""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text

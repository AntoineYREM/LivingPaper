"""The prices of the models (evals/prices.json, PriceList in .NET): USD (or another currency) per million tokens for the input, the
cached input and the output of a model, with the name to show for it. A model that is not in the file simply has no cost shown, never
a guessed one. A model that runs on your own computer is listed at 0."""

import math
from dataclasses import dataclass
from pathlib import Path

from livingpaper.evals.files import EvalError, is_blank, member, number_of, read_json_file, text_of, whole_of
from livingpaper.evals.records import TokenUsage

MAX_FILE_BYTES = 262_144
MAX_MODELS = 1000


@dataclass(frozen=True)
class ModelPrice:
    input: float
    cached_input: float | None
    output: float
    name: str | None = None


class PriceList:
    def __init__(self, currency: str, models: dict[str, ModelPrice]) -> None:
        self.currency = currency
        self.models = models

    def name_of(self, model: str) -> str:
        """The name to show for a model (the charts): the one written in the price file, or the id of the model when it has none."""
        price = self.models.get(model)
        return price.name if price is not None and price.name is not None else model

    def cost_of(self, model: str, tokens: TokenUsage) -> float | None:
        """The tokens at the price of the model. The input tokens are all the tokens of the prompt, those found in the provider's cache
        included: the cached ones are billed at the cache price, the others at the normal one. None when the model has no price."""
        price = self.models.get(model)
        if price is None:
            return None
        cached = min(max(tokens.cached_input, 0), tokens.input)
        cached_price = price.cached_input if price.cached_input is not None else price.input
        return ((tokens.input - cached) * price.input + cached * cached_price + tokens.output * price.output) / 1_000_000


def read_prices(path: Path) -> PriceList:
    name = path.name
    content = read_json_file(path, "price file", MAX_FILE_BYTES)
    currency = text_of(content, "currency")
    models = member(content, "models")
    if whole_of(content, "schemaVersion") != 1 or is_blank(currency) or not isinstance(models, dict) or len(models) > MAX_MODELS:
        raise EvalError(
            f'The price file {name} needs "schemaVersion": 1, a currency and a list of models (at most {MAX_MODELS}).'
        )
    prices: dict[str, ModelPrice] = {}
    for model, entry in models.items():
        values = [number_of(entry, key) for key in ("input", "output")]
        cached = number_of(entry, "cachedInput")
        has_cached = member(entry, "cachedInput") is not None
        if (
            not isinstance(entry, dict)
            or any(value is None or value < 0 or not math.isfinite(value) for value in values)
            or (has_cached and (cached is None or cached < 0))
        ):
            raise EvalError(f"The price of a model in {name} must be a number that is not negative.")
        shown = text_of(entry, "name")
        prices[model] = ModelPrice(values[0] or 0.0, cached, values[1] or 0.0, None if is_blank(shown) else (shown or "").strip())
    return PriceList((currency or "").strip(), prices)

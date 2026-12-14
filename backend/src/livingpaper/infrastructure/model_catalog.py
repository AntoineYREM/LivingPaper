"""Asks an OpenAI-compatible provider for its models: GET {base_url}/models, answer {"data": [{"id": "gpt-5"}, ...]}. Some say more
of each model (name, context, price, what it gives out), under the names OpenRouter, Groq or Mistral use. A provider that says what
its models give out (OpenRouter) lists its embedding models apart: {base_url}/embeddings/models is read too.

As for every call to a provider: http and https only, private addresses allowed (local models), no redirect followed (the key would
go with it), a time limit and a limit on what is read. A failure never carries the body of an HTTP error, the address or the key:
only a kind and the HTTP status."""

import json
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx2

from livingpaper.application.connections import CatalogModel, ConnectionFailure, ModelListResult
from livingpaper.domain.limits import ProviderLimits, text_length
from livingpaper.domain.providers import ModelKind, has_control_character
from livingpaper.infrastructure.provider_http import address_of

# The most models kept: a gateway to hundreds of models still gives its whole list.
MAX_MODELS = 2000
# OpenRouter's list is about 1 MB for some hundreds of models, with their descriptions; much bigger is not a list.
MAX_BYTES = 8 * 1024 * 1024
# A context or a price beyond these is not one.
MAX_CONTEXT = 100_000_000
MAX_PRICE = Decimal(1_000_000)
CONTEXT_NAMES = ("context_length", "context_window", "max_context_length")


@dataclass(frozen=True)
class _Entry:
    model: CatalogModel
    says_what_it_gives: bool
    # Images or sound only: nothing this application can use.
    gives_nothing_usable: bool


@dataclass(frozen=True)
class _Answer:
    entries: list[_Entry] = field(default_factory=list)
    failure: ConnectionFailure | None = None
    http_status: int | None = None


class OpenAiCompatibleModelCatalog:
    def __init__(self, timeout: float = 30.0, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self.timeout = timeout
        # A transport can be given to the tests, which never reach a real provider.
        self.transport = transport

    async def list_models(self, base_url: str, api_key: str) -> ModelListResult:
        address = address_of(base_url, "models")
        if address is None or has_control_character(api_key or ""):
            # The validator normally stops this earlier; no detail, it could repeat the address or the key.
            return ModelListResult(failure=ConnectionFailure.UNREACHABLE)
        async with httpx2.AsyncClient(
            timeout=httpx2.Timeout(self.timeout, connect=15.0), follow_redirects=False, transport=self.transport
        ) as client:
            main = await self._read_list(client, address, api_key)
            if main.failure is not None:
                return ModelListResult(failure=main.failure, http_status=main.http_status)
            models = [entry.model for entry in main.entries if not entry.gives_nothing_usable]
            second = address_of(base_url, "embeddings/models")
            if any(entry.says_what_it_gives for entry in main.entries) and second is not None:
                # A second list that cannot be read changes nothing: the first one proved the address and the key.
                embeddings = await self._read_list(client, second, api_key)
                seen = {model.id for model in models}
                for entry in embeddings.entries:
                    if entry.model.id not in seen:
                        seen.add(entry.model.id)
                        models.append(replace(entry.model, kind=ModelKind.EMBEDDING))
        if not models:
            return ModelListResult(failure=ConnectionFailure.NO_MODEL_LIST)
        return ModelListResult(models[:MAX_MODELS])

    async def _read_list(self, client: httpx2.AsyncClient, address: str, api_key: str) -> _Answer:
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        try:
            async with client.stream("GET", address, headers=headers) as response:
                if not response.is_success:
                    # The body is not read: an error page can echo the request, and so the key.
                    return _failure_of(response.status_code)
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        return _Answer(failure=ConnectionFailure.NO_MODEL_LIST)
        except httpx2.HTTPError:
            return _Answer(failure=ConnectionFailure.UNREACHABLE)
        entries = _parse(bytes(body))
        return _Answer(entries) if entries else _Answer(failure=ConnectionFailure.NO_MODEL_LIST)


def _failure_of(status: int) -> _Answer:
    if status in (401, 403):
        return _Answer(failure=ConnectionFailure.KEY_REFUSED, http_status=status)
    if status in (404, 405, 501):
        return _Answer(failure=ConnectionFailure.NO_MODEL_LIST, http_status=status)
    return _Answer(failure=ConnectionFailure.PROVIDER_ERROR, http_status=status)


def _parse(content: bytes) -> list[_Entry]:
    try:
        document = json.loads(content, parse_float=Decimal)
    except (ValueError, UnicodeDecodeError):
        return []
    data = document.get("data") if isinstance(document, dict) else None
    if not isinstance(data, list):
        return []
    entries: list[_Entry] = []
    seen: set[str] = set()
    for element in data:
        model_id = _short_text(element, "id") if isinstance(element, dict) else None
        if model_id is not None and model_id not in seen:
            seen.add(model_id)
            entries.append(_to_entry(element, model_id))
            if len(entries) == MAX_MODELS:
                break
    return entries


def _to_entry(element: dict[str, Any], model_id: str) -> _Entry:
    architecture = element.get("architecture")
    outputs = architecture.get("output_modalities") if isinstance(architecture, dict) else None
    gives = [item for item in outputs if isinstance(item, str)] if isinstance(outputs, list) else None
    if gives is None:
        kind = ModelKind.UNKNOWN
    elif "embeddings" in gives:
        kind = ModelKind.EMBEDDING
    elif "text" in gives:
        kind = ModelKind.CHAT
    else:
        kind = ModelKind.UNKNOWN
    pricing = element.get("pricing") if isinstance(element.get("pricing"), dict) else None
    name = _short_text(element, "name")
    model = CatalogModel(
        model_id,
        label=None if name == model_id else name,
        kind=kind,
        context=next((context for context in (_context(element, name) for name in CONTEXT_NAMES) if context is not None), None),
        input_price=_per_million(pricing, "prompt") if pricing else None,
        output_price=_per_million(pricing, "completion") if pricing else None,
    )
    return _Entry(model, gives is not None, bool(gives) and kind == ModelKind.UNKNOWN)


def _short_text(element: dict[str, Any], name: str) -> str | None:
    value = element.get(name)
    if isinstance(value, str) and 0 < text_length(value) <= ProviderLimits.MODEL and not has_control_character(value):
        return value
    return None


def _context(element: dict[str, Any], name: str) -> int | None:
    value = element.get(name)
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value <= MAX_CONTEXT:
        return value
    return None


def _per_million(pricing: dict[str, Any], name: str) -> Decimal | None:
    """A price is given in dollars for one token, as text or as a number. A negative one means "it varies"."""
    value = pricing.get(name)
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        return None
    try:
        per_token = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    if not per_token.is_finite() or per_token < 0 or per_token > MAX_PRICE / 1_000_000:
        return None
    per_million = (per_token * 1_000_000).normalize()
    # Without its trailing zeros, and never in the form 1E+1.
    return per_million.quantize(Decimal(1)) if per_million.as_tuple().exponent > 0 else per_million  # type: ignore[operator]

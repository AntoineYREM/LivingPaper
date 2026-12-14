"""What the application learns when it asks a provider something: its list of models, or whether a model answers. Nothing here
ever holds a key or an address: it is shown to the user and logged."""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from livingpaper.domain.providers import LlmProvider, ModelKind


class ConnectionFailure(StrEnum):
    """Why asking a provider failed, in terms of what the user can fix on the settings page."""

    # Nothing answers at the address, or not in time.
    UNREACHABLE = "Unreachable"
    # The provider refused the key (HTTP 401 or 403).
    KEY_REFUSED = "KeyRefused"
    # The provider does not know the model (HTTP 404, or 400 for the providers that answer that way).
    MODEL_UNKNOWN = "ModelUnknown"
    # The provider answered, but not with a usable reply: unreadable, empty, cut or filtered.
    INVALID_RESPONSE = "InvalidResponse"
    # Another error of the provider (busy, failing, redirecting...). The HTTP status is given.
    PROVIDER_ERROR = "ProviderError"
    # The provider has no list of its models (HTTP 404, 405, 501, or an answer that is not a list). Only for a list.
    NO_MODEL_LIST = "NoModelList"
    # The prompts file cannot be used, so the test message could not be built. detail says what to fix.
    PROMPT_FILE = "PromptFile"


@dataclass(frozen=True)
class ConnectionTestResult:
    success: bool
    failure: ConnectionFailure | None = None
    http_status: int | None = None
    # Short technical text in English, only for PROMPT_FILE (the file name and the prompt to fix).
    detail: str | None = None

    @property
    def is_refusal(self) -> bool:
        """The provider answered no, and would say no again: a 4xx other than "too slow" and "too many requests", or "not
        implemented". A slow, unreachable or failing provider is not a refusal."""
        status = self.http_status
        return status is not None and ((400 <= status < 500 and status not in (408, 429)) or status == 501)

    @classmethod
    def ok(cls) -> "ConnectionTestResult":
        return cls(True)

    @classmethod
    def failed(
        cls, failure: ConnectionFailure, http_status: int | None = None, detail: str | None = None
    ) -> "ConnectionTestResult":
        return cls(False, failure, http_status, detail)


@dataclass(frozen=True)
class CatalogModel:
    """A model of the list of a provider. id is the name the provider knows it by. The rest is what the provider said of it, all
    optional (most lists give names only)."""

    id: str
    label: str | None = None
    kind: ModelKind = ModelKind.UNKNOWN
    context: int | None = None
    input_price: Decimal | None = None
    output_price: Decimal | None = None


@dataclass(frozen=True)
class ModelListResult:
    models: list[CatalogModel] = field(default_factory=list)
    failure: ConnectionFailure | None = None
    http_status: int | None = None

    @property
    def success(self) -> bool:
        return self.failure is None


class ModelCatalog(Protocol):
    async def list_models(self, base_url: str, api_key: str) -> ModelListResult:
        """GET {base_url}/models. Never raises for a failure of the provider: it is the result. api_key: empty for a local server."""
        ...


class ConnectionTester(Protocol):
    """Checks that a model works before it is saved: the address answers, the key is accepted, the model exists and the reply is
    usable. Neither method raises for a failure of the provider: it is the result."""

    async def test_chat(self, provider: LlmProvider) -> ConnectionTestResult:
        """One short chat call."""
        ...

    async def test_embedding(self, provider: LlmProvider) -> ConnectionTestResult:
        """One short text turned into a vector: what an embedding model can do."""
        ...

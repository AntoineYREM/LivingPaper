"""The providers the user connects (any OpenAI-compatible API) and the models kept from them.

A key is a secret and an address may carry credentials ("https://user:password@host"), so the text of these objects (repr, which
ends up in logs and error pages) never shows either."""

import unicodedata
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum
from urllib.parse import urlsplit

from livingpaper.domain.errors import FieldError
from livingpaper.domain.limits import ProviderLimits, text_length


class ModelKind(StrEnum):
    """What a model does, when the provider says it. Unknown: it did not (most lists give names only)."""

    UNKNOWN = "Unknown"
    CHAT = "Chat"
    EMBEDDING = "Embedding"


class ModelUse(StrEnum):
    ANALYSIS = "Analysis"
    CHAT = "Chat"
    EMBEDDING = "Embedding"


@dataclass(frozen=True)
class ProviderAccount:
    """A provider the user connected, with its address and key once for all the models kept from it."""

    id: str
    name: str
    base_url: str = field(repr=False)
    api_key: str = field(repr=False)


@dataclass(frozen=True)
class KeptModel:
    """A model the user kept from a provider. model is the name the provider knows it by. The rest is what the provider said of it
    when it was kept, all optional: a name to show, what it does, how much it can read at once (in tokens) and its price (in
    dollars for a million tokens)."""

    id: str
    account_id: str
    model: str
    label: str | None = None
    kind: ModelKind = ModelKind.UNKNOWN
    context: int | None = None
    input_price: Decimal | None = None
    output_price: Decimal | None = None


@dataclass(frozen=True)
class LlmProvider:
    """A kept model with the address and key of its provider: what the application calls."""

    id: str
    name: str
    base_url: str = field(repr=False)
    api_key: str = field(repr=False)
    model: str


# ---- What a model needs to serve a use ----

# The notes of a long novel are read at once when the characters and the story are written.
ANALYSIS_CONTEXT = 64_000
# The system prompt with the passages and the conversation (docs/specs/rag.md).
CHAT_CONTEXT = 8_192
# A passage of at most 2,000 characters with its scene.
EMBEDDING_CONTEXT = 2_000


def minimum_context(use: ModelUse) -> int:
    return {ModelUse.ANALYSIS: ANALYSIS_CONTEXT, ModelUse.CHAT: CHAT_CONTEXT}.get(use, EMBEDDING_CONTEXT)


def fits(kind: ModelKind, context: int | None, use: ModelUse) -> bool:
    """A model whose kind or context the provider did not give is never refused: the application does not know, and the call
    itself will tell."""
    wrong_kind = kind == ModelKind.CHAT if use == ModelUse.EMBEDDING else kind == ModelKind.EMBEDDING
    return not wrong_kind and (context is None or context >= minimum_context(use))


def model_fits(model: KeptModel, use: ModelUse) -> bool:
    return fits(model.kind, model.context, use)


def is_usable(kind: ModelKind, context: int | None) -> bool:
    """False for a model that can serve no use: it is not offered."""
    return fits(kind, context, ModelUse.CHAT) or fits(kind, context, ModelUse.EMBEDDING)


# ---- The rules of a provider typed by the user ----


class ProviderErrors:
    """The codes of FieldError for a provider. The interface turns each code into a sentence, in the user's language."""

    REQUIRED = "required"
    TOO_LONG = "too_long"
    INVALID_CHARACTERS = "invalid_characters"
    # The name is already used by another provider.
    TAKEN = "taken"
    # The base URL is not an absolute URL.
    INVALID = "invalid"
    # The base URL is not http or https.
    SCHEME = "scheme"
    # The base URL contains a user name or a password. It is stored in clear: the key goes in the key field.
    CREDENTIALS = "credentials"
    QUERY_OR_FRAGMENT = "query_or_fragment"
    # Not about one field (the field is empty): the maximum number of providers is reached.
    TOO_MANY = "too_many"
    # The model is not among the models the provider offered.
    NOT_IN_LIST = "not_in_list"


@dataclass(frozen=True)
class ProviderDraft:
    """What the user typed to add a provider, before it is validated. Any field can be missing."""

    name: str | None = None
    base_url: str | None = field(default=None, repr=False)
    api_key: str | None = field(default=None, repr=False)
    model: str | None = None

    def normalized(self) -> "ProviderDraft":
        """The same fields with the spaces and line breaks around them removed (a key pasted with a trailing newline is common)
        and missing fields as empty text."""
        return ProviderDraft(
            (self.name or "").strip(), (self.base_url or "").strip(), (self.api_key or "").strip(), (self.model or "").strip()
        )


def has_control_character(text: str) -> bool:
    return any(unicodedata.category(char) == "Cc" for char in text)


def validate_provider(draft: ProviderDraft, existing_names: list[str], include_model: bool = True) -> list[FieldError]:
    """The rules a provider must follow before it is tried and saved, in the order of the form: name, base URL, key, model.
    include_model: False for the first step, where the model is not chosen yet.

    Private addresses (localhost, 192.168.x.x, host.docker.internal) are allowed on purpose, so local models (Ollama, LM Studio)
    work: the application is meant to be run by one person, and the README says it must not be exposed without protection."""
    normalized = draft.normalized()
    checks = [
        ("name", _check_name(normalized.name or "", existing_names)),
        ("baseUrl", check_base_url(normalized.base_url or "")),
        ("apiKey", check_api_key(normalized.api_key or "")),
    ]
    if include_model:
        checks.append(("model", check_model_name(normalized.model or "")))
    return [FieldError(name, code) for name, code in checks if code is not None]


def _check_name(name: str, existing_names: list[str]) -> str | None:
    if not name:
        return ProviderErrors.REQUIRED
    if text_length(name) > ProviderLimits.NAME:
        return ProviderErrors.TOO_LONG
    if has_control_character(name):
        return ProviderErrors.INVALID_CHARACTERS
    if any((existing or "").strip().upper() == name.upper() for existing in existing_names):
        return ProviderErrors.TAKEN
    return None


def check_base_url(url: str) -> str | None:
    if not url:
        return ProviderErrors.REQUIRED
    if text_length(url) > ProviderLimits.BASE_URL:
        return ProviderErrors.TOO_LONG
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - reading it checks it
    except ValueError:
        return ProviderErrors.INVALID
    scheme = parts.scheme.lower()
    web = scheme in {"http", "https"}
    # The text itself must start with the scheme ("/v1" is not an address), and a web address names its host.
    if not scheme or not url.lower().startswith(scheme + ":") or (web and not parts.hostname) or any(c.isspace() for c in url):
        return ProviderErrors.INVALID
    if not web:
        return ProviderErrors.SCHEME
    if parts.username is not None or parts.password is not None:
        return ProviderErrors.CREDENTIALS
    if parts.query or parts.fragment:
        return ProviderErrors.QUERY_OR_FRAGMENT
    return None


def check_api_key(key: str) -> str | None:
    """An empty key is fine: a local server needs none. A control character (a line break in the middle) would break the
    Authorization header."""
    if text_length(key) > ProviderLimits.API_KEY:
        return ProviderErrors.TOO_LONG
    return ProviderErrors.INVALID_CHARACTERS if has_control_character(key) else None


def check_model_name(model: str) -> str | None:
    if not model:
        return ProviderErrors.REQUIRED
    if text_length(model) > ProviderLimits.MODEL:
        return ProviderErrors.TOO_LONG
    return ProviderErrors.INVALID_CHARACTERS if has_control_character(model) else None


# ---- The settings: providers, kept models and the model of each use ----


class SettingsRuleError(Exception):
    """A change the caller should have checked first (a duplicate, too many)."""


class LlmSettings:
    """The user's providers, the models kept from them, and which model is used for analyzing books, which one for chatting and,
    optionally, which one turns text into vectors (to find passages of a book). Analysis and chat can share a model or not (a
    cheap one to read books, a better one to chat). The ids of the three uses are those of kept models."""

    def __init__(self) -> None:
        self.accounts: list[ProviderAccount] = []
        self.models: list[KeptModel] = []
        self.analysis_model_id: str | None = None
        self.chat_model_id: str | None = None
        self.embedding_model_id: str | None = None
        # Providers whose key was stored but cannot be decrypted any more (the encryption key of the application was lost). Their
        # models cannot be used until the key is replaced.
        self.unreadable_account_ids: set[str] = set()

    @classmethod
    def restore(
        cls,
        accounts: list[ProviderAccount],
        models: list[KeptModel],
        analysis_model_id: str | None,
        chat_model_id: str | None,
        embedding_model_id: str | None,
        unreadable_account_ids: list[str] | None = None,
    ) -> "LlmSettings":
        """Rebuilds the settings from storage. Nothing is chosen by itself; the choice of a model that does not exist is dropped.
        Raises ValueError when two providers share an id or a name, when two models share an id, when a model has no provider, or
        when there are too many."""
        settings = cls()
        try:
            for account in accounts:
                settings.add_account(account)
            for model in models:
                settings.keep(model, fill=False)
        except SettingsRuleError as error:
            raise ValueError(str(error)) from None
        settings.analysis_model_id = analysis_model_id if settings.find_model(analysis_model_id) else None
        settings.chat_model_id = chat_model_id if settings.find_model(chat_model_id) else None
        settings.embedding_model_id = embedding_model_id if settings.find_model(embedding_model_id) else None
        settings.unreadable_account_ids = {id_ for id_ in unreadable_account_ids or [] if settings.find_account(id_)}
        return settings

    @property
    def providers(self) -> list[LlmProvider]:
        return [self._callable(model) for model in self.models]

    @property
    def unreadable_key_model_ids(self) -> list[str]:
        return [model.id for model in self.models if model.account_id in self.unreadable_account_ids]

    @property
    def analysis_provider(self) -> LlmProvider | None:
        return self._find(self.analysis_model_id)

    @property
    def chat_provider(self) -> LlmProvider | None:
        return self._find(self.chat_model_id)

    @property
    def embedding_provider(self) -> LlmProvider | None:
        return self._find(self.embedding_model_id)

    # Each use is disabled until a usable model is chosen, for instance after the chosen one was removed.
    @property
    def is_analysis_enabled(self) -> bool:
        return self._is_usable(self.analysis_model_id)

    @property
    def is_chat_enabled(self) -> bool:
        return self._is_usable(self.chat_model_id)

    @property
    def is_embedding_enabled(self) -> bool:
        return self._is_usable(self.embedding_model_id)

    @property
    def has_empty_choice(self) -> bool:
        """A use with no model: the next model kept fills it, if it can do it."""
        return None in (self.analysis_model_id, self.chat_model_id, self.embedding_model_id)

    def add_account(self, account: ProviderAccount) -> None:
        if len(self.accounts) >= ProviderLimits.MAX_PROVIDERS:
            raise SettingsRuleError(f"There cannot be more than {ProviderLimits.MAX_PROVIDERS} providers.")
        if self.find_account(account.id) is not None:
            raise SettingsRuleError("Two providers have the same id.")
        if any(existing.name.strip().upper() == account.name.strip().upper() for existing in self.accounts):
            raise SettingsRuleError("Two providers have the same name.")
        self.accounts.append(account)

    def keep(self, model: KeptModel, fill: bool = True) -> None:
        """Keeps a model of a provider. fill: it is chosen at once for the uses that have none and that it fits, so the application
        is usable; an embedding model fills vectorization alone, and a model of unknown kind is taken for one that chats. A choice
        already made is never replaced."""
        if self.find_account(model.account_id) is None:
            raise SettingsRuleError("A model has no provider.")
        if len(self.models) >= ProviderLimits.MAX_MODELS:
            raise SettingsRuleError(f"There cannot be more than {ProviderLimits.MAX_MODELS} models.")
        if self.find_model(model.id) is not None:
            raise SettingsRuleError("Two models have the same id.")
        if any(existing.account_id == model.account_id and existing.model == model.model for existing in self.models):
            raise SettingsRuleError("This model is already kept.")
        self.models.append(model)
        if not fill:
            return
        if model.kind == ModelKind.EMBEDDING:
            if model_fits(model, ModelUse.EMBEDDING) and self.embedding_model_id is None:
                self.embedding_model_id = model.id
            return
        if model_fits(model, ModelUse.ANALYSIS) and self.analysis_model_id is None:
            self.analysis_model_id = model.id
        if model_fits(model, ModelUse.CHAT) and self.chat_model_id is None:
            self.chat_model_id = model.id

    def remove_model(self, model_id: str) -> bool:
        """A removed model that was chosen is unchosen. Nothing is chosen in its place. Its provider stays."""
        model = self.find_model(model_id)
        if model is None:
            return False
        self.models.remove(model)
        if self.analysis_model_id == model_id:
            self.analysis_model_id = None
        if self.chat_model_id == model_id:
            self.chat_model_id = None
        if self.embedding_model_id == model_id:
            self.embedding_model_id = None
        return True

    def remove_account(self, account_id: str) -> bool:
        """The provider, its key and its models."""
        account = self.find_account(account_id)
        if account is None:
            return False
        for model in [model for model in self.models if model.account_id == account_id]:
            self.remove_model(model.id)
        self.accounts.remove(account)
        self.unreadable_account_ids.discard(account_id)
        return True

    def replace_key(self, account_id: str, api_key: str) -> bool:
        for index, account in enumerate(self.accounts):
            if account.id == account_id:
                self.accounts[index] = replace(account, api_key=api_key)
                self.unreadable_account_ids.discard(account_id)
                return True
        return False

    def select(self, use: ModelUse, model_id: str | None) -> None:
        """None: no model, which disables that use. Raises ValueError for a model that does not exist."""
        if model_id is not None and self.find_model(model_id) is None:
            raise ValueError("There is no such model.")
        if use == ModelUse.ANALYSIS:
            self.analysis_model_id = model_id
        elif use == ModelUse.CHAT:
            self.chat_model_id = model_id
        else:
            self.embedding_model_id = model_id

    def find_account(self, account_id: str | None) -> ProviderAccount | None:
        return next((account for account in self.accounts if account.id == account_id), None) if account_id else None

    def find_model(self, model_id: str | None) -> KeptModel | None:
        return next((model for model in self.models if model.id == model_id), None) if model_id else None

    def set_prices(self, model_id: str, input_price: Decimal | None, output_price: Decimal | None) -> bool:
        """The admin edits the prices used to compute the cost of a call. False when there is no such model."""
        for index, model in enumerate(self.models):
            if model.id == model_id:
                self.models[index] = replace(model, input_price=input_price, output_price=output_price)
                return True
        return False

    def _callable(self, model: KeptModel) -> LlmProvider:
        account = self.find_account(model.account_id)
        assert account is not None  # noqa: S101 - keep() refuses a model without its provider
        return LlmProvider(model.id, account.name, account.base_url, account.api_key, model.model)

    def _find(self, model_id: str | None) -> LlmProvider | None:
        model = self.find_model(model_id)
        return self._callable(model) if model else None

    def _is_usable(self, model_id: str | None) -> bool:
        model = self.find_model(model_id)
        return model is not None and model.account_id not in self.unreadable_account_ids

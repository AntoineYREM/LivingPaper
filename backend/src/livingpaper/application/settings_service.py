"""The use cases of the settings pages: connect a provider, keep models from its list, remove them, replace its key or delete it, and
choose the model for analyzing books, the one for chatting and, optionally, the one for vectorization.

Connecting asks the provider for its list, which proves that the address and the key work. A provider with no list is saved too: a
model is then typed, and tried with a chat call, then, if it fails, an embedding call.

A kept model fills the uses that have no model. One for vectorization is tried first; one of unknown kind is tried to know which:
vectorization alone when it refuses to chat and can vectorize, analysis and chat in every other case (a slow model is never taken
for an embedding model).

Changes are made one at a time (a lock around load, change, save) so two requests never overwrite each other. The calls to the
provider, which can take seconds, are made outside the lock. A key is only ever returned by the *_provider methods, for the server
to call the model. The list of a provider is remembered for a quarter of an hour, so that searching it asks the provider once."""

import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from livingpaper.application.connections import (
    CatalogModel,
    ConnectionFailure,
    ConnectionTester,
    ConnectionTestResult,
    ModelCatalog,
)
from livingpaper.application.settings import SettingsRepository
from livingpaper.domain.errors import FieldError
from livingpaper.domain.limits import ProviderLimits
from livingpaper.domain.providers import (
    KeptModel,
    LlmProvider,
    LlmSettings,
    ModelKind,
    ModelUse,
    ProviderAccount,
    ProviderDraft,
    ProviderErrors,
    model_fits,
    validate_provider,
)

LIST_LIFETIME = timedelta(minutes=15)


@dataclass(frozen=True)
class ProviderSummary:
    """A provider as the settings page shows it. It never carries the key: the key goes from the browser to the server when the
    provider is connected, and never back. key_unreadable: it was saved but can no longer be decrypted, so it must be replaced."""

    id: str
    name: str
    base_url: str
    has_key: bool
    key_unreadable: bool


@dataclass(frozen=True)
class ModelSummary:
    """A kept model as the settings page shows it, with the name and address of its provider. Never the key."""

    id: str
    name: str
    base_url: str
    model: str
    has_key: bool
    key_unreadable: bool
    account_id: str = ""
    label: str | None = None
    kind: ModelKind = ModelKind.UNKNOWN
    context: int | None = None
    input_price: Decimal | None = None
    output_price: Decimal | None = None

    @property
    def display_name(self) -> str:
        return self.label or self.model


@dataclass(frozen=True)
class SettingsView:
    """What the settings page needs to show, with no key."""

    models: list[ModelSummary]
    accounts: list[ProviderSummary]
    analysis_model_id: str | None
    chat_model_id: str | None
    embedding_model_id: str | None
    is_analysis_enabled: bool
    is_chat_enabled: bool

    @property
    def has_empty_choice(self) -> bool:
        return None in (self.analysis_model_id, self.chat_model_id, self.embedding_model_id)


@dataclass(frozen=True)
class ConnectResult:
    provider: ProviderSummary | None
    errors: list[FieldError] = field(default_factory=list)
    failure: ConnectionFailure | None = None
    http_status: int | None = None

    @property
    def succeeded(self) -> bool:
        return self.provider is not None


@dataclass(frozen=True)
class ProviderModels:
    """The models a provider offers. failure: why the list could not be had (NO_MODEL_LIST: it has none, a model is then typed)."""

    provider: ProviderSummary
    models: list[CatalogModel]
    failure: ConnectionFailure | None
    http_status: int | None


@dataclass(frozen=True)
class KeepResult:
    """A model was kept (kept), or refused (errors, or connection for a typed model that answers no call). A kept model may come
    with a failed connection: it was tried for vectorization, failed, and was not chosen."""

    kept: ModelSummary | None
    errors: list[FieldError] = field(default_factory=list)
    connection: ConnectionTestResult | None = None

    @property
    def succeeded(self) -> bool:
        return self.kept is not None


@dataclass(frozen=True)
class ReplaceKeyResult:
    errors: list[FieldError] = field(default_factory=list)
    failure: ConnectionFailure | None = None
    http_status: int | None = None

    @property
    def succeeded(self) -> bool:
        return not self.errors and self.failure is None


@dataclass(frozen=True)
class _RememberedList:
    # The key is kept to forget a list asked with another one. Never printed.
    api_key: str = field(repr=False)
    models: list[CatalogModel]
    at: datetime


def _new_id() -> str:
    return uuid.uuid4().hex


class SettingsService:
    def __init__(
        self,
        repository: SettingsRepository,
        tester: ConnectionTester,
        catalog: ModelCatalog,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.repository = repository
        self.tester = tester
        self.catalog = catalog
        self.clock = clock
        self._lock = asyncio.Lock()
        self._lists: dict[str, _RememberedList] = {}

    def get(self) -> SettingsView:
        settings = self.repository.load()
        return SettingsView(
            [_summarize_model(model, settings) for model in settings.models],
            [_summarize_account(account, settings) for account in settings.accounts],
            settings.analysis_model_id,
            settings.chat_model_id,
            settings.embedding_model_id,
            settings.is_analysis_enabled,
            settings.is_chat_enabled,
        )

    async def connect(self, draft: ProviderDraft) -> ConnectResult:
        """Asks the provider for its models, which proves that the address and the key work, then saves it with no model."""
        normalized = draft.normalized()
        errors = _validate_account(normalized, self.repository.load())
        if errors:
            return ConnectResult(None, errors)
        listed = await self.catalog.list_models(normalized.base_url or "", normalized.api_key or "")
        if listed.failure is not None and listed.failure != ConnectionFailure.NO_MODEL_LIST:
            return ConnectResult(None, [], listed.failure, listed.http_status)
        account = ProviderAccount(_new_id(), normalized.name or "", normalized.base_url or "", normalized.api_key or "")
        added: ProviderSummary | None = None

        def change(settings: LlmSettings) -> bool:
            nonlocal errors, added
            # Read again: the settings may have changed while the provider was asked.
            errors = _validate_account(normalized, settings)
            if errors:
                return False
            settings.add_account(account)
            added = _summarize_account(account, settings)
            return True

        await self._change(change)
        if added is not None and listed.success:
            self._remember(account, listed.models)
        return ConnectResult(added, errors)

    async def get_models(self, account_id: str, refresh: bool = False) -> ProviderModels | None:
        """refresh: ask the provider again. None when there is no such provider."""
        settings = self.repository.load()
        account = settings.find_account(account_id)
        if account is None:
            return None
        summary = _summarize_account(account, settings)
        if summary.key_unreadable:
            return ProviderModels(summary, [], None, None)
        return await self._list_of(account, summary, refresh)

    async def keep(self, account_id: str, model: str | None) -> KeepResult | None:
        """Keeps a model of the list of a provider. None when there is no such provider."""
        settings = self.repository.load()
        account = settings.find_account(account_id)
        if account is None:
            return None
        kept = _already_kept(settings, account_id, model)
        if kept is not None:
            return KeepResult(kept)
        listed = await self._list_of(account, _summarize_account(account, settings), refresh=False)
        offered = next((candidate for candidate in listed.models if candidate.id == model), None)
        if offered is None:
            if listed.failure is not None and listed.failure != ConnectionFailure.NO_MODEL_LIST:
                return KeepResult(None, [], ConnectionTestResult.failed(listed.failure, listed.http_status))
            return _refused("model", ProviderErrors.NOT_IN_LIST)
        added = KeptModel(
            _new_id(),
            account_id,
            offered.id,
            label=offered.label,
            kind=offered.kind,
            context=offered.context,
            input_price=offered.input_price,
            output_price=offered.output_price,
        )
        provider = LlmProvider(added.id, account.name, account.base_url, account.api_key, added.model)
        fill = True
        refusal: ConnectionTestResult | None = None
        if added.kind == ModelKind.UNKNOWN and settings.has_empty_choice and await self._only_vectorizes(provider):
            added = replace(added, kind=ModelKind.EMBEDDING)
        elif added.kind == ModelKind.EMBEDDING and settings.embedding_model_id is None and model_fits(added, ModelUse.EMBEDDING):
            test = await self.tester.test_embedding(provider)
            if not test.success:
                fill, refusal = False, test
        return await self._save_model(added, fill, refusal)

    async def keep_typed(self, account_id: str, model: str | None) -> KeepResult | None:
        """For a provider with no list: the typed model is tried with a chat call, then an embedding call; one success is enough."""
        settings = self.repository.load()
        account = settings.find_account(account_id)
        if account is None:
            return None
        draft = ProviderDraft(account.name, account.base_url, "", model).normalized()
        errors = [error for error in validate_provider(draft, []) if error.field == "model"]
        if errors:
            return KeepResult(None, errors)
        kept = _already_kept(settings, account_id, draft.model)
        if kept is not None:
            return KeepResult(kept)
        listed = await self._list_of(account, _summarize_account(account, settings), refresh=False)
        if listed.failure != ConnectionFailure.NO_MODEL_LIST:
            if listed.failure is not None:
                return KeepResult(None, [], ConnectionTestResult.failed(listed.failure, listed.http_status))
            return _refused("model", ProviderErrors.NOT_IN_LIST)
        added = KeptModel(_new_id(), account_id, draft.model or "")
        provider = LlmProvider(added.id, account.name, account.base_url, account.api_key, added.model)
        chat = await self.tester.test_chat(provider)
        if not chat.success:
            # An unusable prompts file would fail the second test too.
            if chat.failure == ConnectionFailure.PROMPT_FILE or not (await self.tester.test_embedding(provider)).success:
                return KeepResult(None, [], chat)
            if chat.is_refusal:
                added = replace(added, kind=ModelKind.EMBEDDING)
        return await self._save_model(added, True, None)

    async def drop(self, model_id: str) -> bool:
        """False when there is no such model. Its provider stays."""
        return await self._change(lambda settings: settings.remove_model(model_id))

    async def delete_provider(self, account_id: str) -> bool:
        """The provider, its key and its models. False when there is no such provider."""
        deleted = await self._change(lambda settings: settings.remove_account(account_id))
        self._lists.pop(account_id, None)
        return deleted

    async def replace_key(self, account_id: str, api_key: str | None) -> ReplaceKeyResult | None:
        """The new key is saved once the provider accepted it. None when there is no such provider."""
        settings = self.repository.load()
        account = settings.find_account(account_id)
        if account is None:
            return None
        draft = ProviderDraft(account.name, account.base_url, api_key, None).normalized()
        errors = [error for error in validate_provider(draft, [], include_model=False) if error.field == "apiKey"]
        if errors:
            return ReplaceKeyResult(errors)
        new_key = draft.api_key or ""
        listed = await self.catalog.list_models(account.base_url, new_key)
        if listed.failure is not None and listed.failure != ConnectionFailure.NO_MODEL_LIST:
            return ReplaceKeyResult([], listed.failure, listed.http_status)
        if not await self._change(lambda current: current.replace_key(account_id, new_key)):
            return None
        if listed.success:
            self._remember(replace(account, api_key=new_key), listed.models)
        return ReplaceKeyResult()

    async def select(self, use: ModelUse, model_id: str | None) -> bool:
        """For analysis and chat. None: no model, which disables that use. False when there is no such model, or it cannot serve
        that use (a choice already made is always accepted)."""

        def change(settings: LlmSettings) -> bool:
            if not _may_choose(settings, model_id, _chosen(settings, use), use):
                return False
            return _try_select(settings, use, model_id)

        return await self._change(change)

    async def select_for_embedding(self, model_id: str | None) -> ConnectionTestResult | None:
        """A model that was not already chosen is tried first, and kept out when it cannot vectorize: the previous choice then stays.
        None when there is no such model."""
        if model_id is not None:
            current = self.repository.load()
            provider = next((candidate for candidate in current.providers if candidate.id == model_id), None)
            if provider is None or not _may_choose(current, model_id, current.embedding_model_id, ModelUse.EMBEDDING):
                return None
            if model_id != current.embedding_model_id:
                test = await self.tester.test_embedding(provider)
                if not test.success:
                    return test
        # The model may have been deleted while it was tried.
        saved = await self._change(lambda settings: _try_select(settings, ModelUse.EMBEDDING, model_id))
        return ConnectionTestResult.ok() if saved else None

    def analysis_provider(self) -> LlmProvider | None:
        """The model chosen to analyze books, with its key, for the server to call. None when none is chosen or its key cannot be
        read: the analysis is then disabled."""
        settings = self.repository.load()
        return settings.analysis_provider if settings.is_analysis_enabled else None

    def chat_provider(self) -> LlmProvider | None:
        settings = self.repository.load()
        return settings.chat_provider if settings.is_chat_enabled else None

    def embedding_provider(self) -> LlmProvider | None:
        settings = self.repository.load()
        return settings.embedding_provider if settings.is_embedding_enabled else None

    async def set_prices(self, model_id: str, input_price: Decimal | None, output_price: Decimal | None) -> bool:
        """The prices of a kept model, edited by the admin. False when there is no such model."""
        return await self._change(lambda settings: settings.set_prices(model_id, input_price, output_price))

    async def _save_model(self, model: KeptModel, fill: bool, refusal: ConnectionTestResult | None) -> KeepResult:
        result = _refused("model", ProviderErrors.NOT_IN_LIST)  # What stays when the provider was deleted meanwhile.

        def change(settings: LlmSettings) -> bool:
            nonlocal result
            if settings.find_account(model.account_id) is None:
                return False
            kept = _already_kept(settings, model.account_id, model.model)
            if kept is not None:
                result = KeepResult(kept)
                return False
            if len(settings.models) >= ProviderLimits.MAX_MODELS:
                result = _refused("", ProviderErrors.TOO_MANY)
                return False
            settings.keep(model, fill)
            result = KeepResult(_summarize_model(model, settings), [], refusal)
            return True

        await self._change(change)
        return result

    async def _list_of(self, account: ProviderAccount, summary: ProviderSummary, refresh: bool) -> ProviderModels:
        remembered = self._lists.get(account.id)
        if (
            not refresh
            and remembered is not None
            and remembered.api_key == account.api_key
            and self.clock() - remembered.at <= LIST_LIFETIME
        ):
            return ProviderModels(summary, remembered.models, None, None)
        listed = await self.catalog.list_models(account.base_url, account.api_key)
        if listed.success:
            self._remember(account, listed.models)
        else:
            # What was remembered may no longer be true: the provider is asked again next time.
            self._lists.pop(account.id, None)
        return ProviderModels(summary, listed.models, listed.failure, listed.http_status)

    def _remember(self, account: ProviderAccount, models: list[CatalogModel]) -> None:
        self._lists[account.id] = _RememberedList(account.api_key, models, self.clock())

    async def _only_vectorizes(self, provider: LlmProvider) -> bool:
        """True only on proof: the chat is refused and the embedding call works."""
        return (await self.tester.test_chat(provider)).is_refusal and (await self.tester.test_embedding(provider)).success

    async def _change(self, change: Callable[[LlmSettings], bool]) -> bool:
        async with self._lock:
            # Reading, decrypting and writing the file (with its fsync) is made in a thread: the loop serves the chat meanwhile.
            return await asyncio.to_thread(self._apply, change)

    def _apply(self, change: Callable[[LlmSettings], bool]) -> bool:
        settings = self.repository.load()
        if not change(settings):
            return False
        self.repository.save(settings)
        return True


def _chosen(settings: LlmSettings, use: ModelUse) -> str | None:
    return {
        ModelUse.ANALYSIS: settings.analysis_model_id,
        ModelUse.CHAT: settings.chat_model_id,
        ModelUse.EMBEDDING: settings.embedding_model_id,
    }[use]


def _may_choose(settings: LlmSettings, model_id: str | None, current: str | None, use: ModelUse) -> bool:
    if model_id is None or model_id == current:
        return True
    chosen = settings.find_model(model_id)
    return chosen is not None and model_fits(chosen, use)


def _try_select(settings: LlmSettings, use: ModelUse, model_id: str | None) -> bool:
    try:
        settings.select(use, model_id)
    except ValueError:
        return False
    return True


def _refused(field_name: str, code: str) -> KeepResult:
    return KeepResult(None, [FieldError(field_name, code)])


def _already_kept(settings: LlmSettings, account_id: str, model: str | None) -> ModelSummary | None:
    kept = next(
        (candidate for candidate in settings.models if candidate.account_id == account_id and candidate.model == model), None
    )
    return _summarize_model(kept, settings) if kept else None


def _validate_account(normalized: ProviderDraft, settings: LlmSettings) -> list[FieldError]:
    if len(settings.accounts) >= ProviderLimits.MAX_PROVIDERS:
        return [FieldError("", ProviderErrors.TOO_MANY)]
    return validate_provider(normalized, [account.name for account in settings.accounts], include_model=False)


def _summarize_account(account: ProviderAccount, settings: LlmSettings) -> ProviderSummary:
    return ProviderSummary(
        account.id, account.name, account.base_url, bool(account.api_key), account.id in settings.unreadable_account_ids
    )


def _summarize_model(model: KeptModel, settings: LlmSettings) -> ModelSummary:
    account = settings.find_account(model.account_id)
    assert account is not None  # noqa: S101 - a kept model always has its provider
    return ModelSummary(
        model.id,
        account.name,
        account.base_url,
        model.model,
        bool(account.api_key),
        account.id in settings.unreadable_account_ids,
        account_id=model.account_id,
        label=model.label,
        kind=model.kind,
        context=model.context,
        input_price=model.input_price,
        output_price=model.output_price,
    )

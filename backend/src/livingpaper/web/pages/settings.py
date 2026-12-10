"""The settings page (Settings.cshtml in .NET): which kept model analyzes books, chats and does vectorization, then the providers
with their models, and connecting a new one. The models of a provider are searched on a page of their own (provider.py).

Everything is a form or a link, so it works with no script. A key goes from a form to the server and never back: nothing given to
the template can carry one, and a form shown again is shown without it. A change that works goes back to the page (POST, redirect,
GET), so reloading never repeats it; the sentence of what was done travels in a cookie."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.datastructures import FormData
from starlette.responses import RedirectResponse, Response

from livingpaper.application.connections import ConnectionFailure
from livingpaper.application.settings import OPENROUTER, PRESETS, ProviderPreset, SettingsFileError, find_preset
from livingpaper.application.settings_service import ConnectResult, ModelSummary, SettingsService, SettingsView
from livingpaper.domain.errors import FieldError
from livingpaper.domain.limits import ProviderLimits
from livingpaper.domain.providers import ModelUse, ProviderDraft, ProviderErrors, fits
from livingpaper.web.error_summary import ErrorSummary
from livingpaper.web.llm_presenter import embedding_failure, failure_text, field_problem, price, use_name
from livingpaper.web.localization.localizer import Localizer
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import SETTINGS_NOTICE, forget_text_notice, read_text_notice, set_text_notice
from livingpaper.web.pages.common import is_handler, llm_settings_of
from livingpaper.web.templating import templates_of

router = APIRouter()

USES = (ModelUse.ANALYSIS, ModelUse.CHAT, ModelUse.EMBEDDING)
USE_NAMES = {ModelUse.ANALYSIS: "analysis", ModelUse.CHAT: "chat", ModelUse.EMBEDDING: "embedding"}
# The ids of the fields that connect a provider, in the order of the form.
ADD_FIELDS = ("add-name", "add-url", "add-key")
FIELD_IDS = {"name": "add-name", "baseUrl": "add-url"}
LABELS = {"name": "settings.add.name", "baseUrl": "settings.add.baseUrl"}


@dataclass
class _Page:
    """What the template shows. Never a key."""

    view: SettingsView | None = None
    file_problem: str | None = None
    notice: str | None = None
    adding: ProviderPreset | None = None
    typed_name: str | None = None
    typed_url: str | None = None
    field_errors: dict[str, str] | None = None
    summary: ErrorSummary | None = None
    open_use: ModelUse | None = None
    key_form_of: str | None = None


def _chosen_id(view: SettingsView, use: ModelUse) -> str | None:
    return {ModelUse.ANALYSIS: view.analysis_model_id, ModelUse.CHAT: view.chat_model_id}.get(use, view.embedding_model_id)


def _context(page: _Page, t: Localizer, passage_problem: str | None) -> dict[str, Any]:
    view = page.view

    def chosen(use: ModelUse) -> ModelSummary | None:
        return next((model for model in view.models if model.id == _chosen_id(view, use)), None) if view else None

    def candidates(use: ModelUse) -> list[ModelSummary]:
        """The kept models a use can take: those that fit it, and the one it has."""
        if view is None:
            return []
        return [model for model in view.models if model.id == _chosen_id(view, use) or fits(model.kind, model.context, use)]

    def models_of(account_id: str) -> list[ModelSummary]:
        return [model for model in view.models if model.account_id == account_id] if view else []

    def uses_of(model_id: str) -> list[ModelUse]:
        return [use for use in USES if view is not None and _chosen_id(view, use) == model_id]

    return {
        "page": page,
        "accounts": view.accounts if view else [],
        "connected": bool(view and view.accounts),
        "uses": USES,
        "use_names": USE_NAMES,
        "embedding": ModelUse.EMBEDDING,
        "presets": PRESETS,
        "errors": page.field_errors or {},
        # Why the passages of the books cannot be kept here (the extension or the file), as .NET says it.
        "passage_problem": passage_problem,
        "chosen": chosen,
        "candidates": candidates,
        "models_of": models_of,
        "uses_of": uses_of,
        "use_name": lambda use: use_name(t, use),
        "price": lambda model: price(t, model.kind, model.input_price, model.output_price),
    }


def _render(request: Request, page: _Page, status_code: int = 200) -> Response:
    t = localizer_of(request)
    problem = request.app.state.passages.check()
    context = _context(page, t, None if problem is None else str(problem))
    return templates_of(request).response(request, "settings.html", context, status_code=status_code)


async def _guard(request: Request, handler: Callable[[SettingsService, Localizer], Awaitable[Response]]) -> Response:
    """Runs a handler; an unusable settings file becomes a page that says so (the file is never touched)."""
    t = localizer_of(request)
    try:
        return await handler(llm_settings_of(request), t)
    except SettingsFileError as error:
        problem = t("settings.file.broken", file=error.file_name, problem=error.problem)
        return _render(request, _Page(file_problem=problem), status_code=500)


def _back(t: Localizer, key: str, **values: str) -> Response:
    response = RedirectResponse("/settings", status_code=302)
    set_text_notice(response, SETTINGS_NOTICE, key, **values)
    return response


@router.get("/settings")
async def settings_page(request: Request, add: str | None = None) -> Response:
    async def show(settings: SettingsService, t: Localizer) -> Response:
        view = settings.get()
        # With no provider yet, connecting one is what comes next.
        adding = find_preset(add) or (OPENROUTER if not view.accounts else None)
        page = _Page(view, notice=read_text_notice(request, SETTINGS_NOTICE, t), adding=adding)
        if adding is not None:
            page.typed_url = adding.base_url
        response = _render(request, page)
        forget_text_notice(request, response, SETTINGS_NOTICE)
        return response

    return await _guard(request, show)


@router.post("/settings")
async def settings_post(request: Request, handler: str | None = None) -> Response:
    found = next((action for name, action in _ACTIONS if is_handler(handler, name)), None)
    if found is None:
        raise HTTPException(status_code=400)
    action = found
    form = await request.form()

    async def run(settings: SettingsService, t: Localizer) -> Response:
        return await action(request, form, settings, t)

    return await _guard(request, run)


def _text(form: FormData, name: str) -> str | None:
    value = form.get(name)
    return value if isinstance(value, str) else None


async def _connect(request: Request, form: FormData, settings: SettingsService, t: Localizer) -> Response:
    chosen = find_preset(_text(form, "preset"))
    if chosen is None:
        raise HTTPException(status_code=400)
    view = settings.get()
    name, api_key = _text(form, "name"), _text(form, "apiKey")
    # A known provider has its name and its address: only what its form asks for is read from it.
    typed_name = name if chosen.asks_name else _free_name(view, chosen.name)
    address = _text(form, "baseUrl") if chosen.asks_address else chosen.base_url
    if chosen.needs_key and not (api_key or "").strip():
        result = ConnectResult(None, [FieldError("apiKey", ProviderErrors.REQUIRED)])
    else:
        result = await settings.connect(ProviderDraft(typed_name, address, api_key))
    if result.provider is not None:
        return RedirectResponse(f"/settings/providers/{result.provider.id}", status_code=302)
    page = _Page(view, adding=chosen, typed_name=name, typed_url=address)
    _refuse_connection(page, chosen, result, t)
    return _render(request, page)


async def _select(request: Request, form: FormData, settings: SettingsService, t: Localizer) -> Response:
    """One use at a time. An empty model is "none": that use is turned off. A model for vectorization is tried first."""
    use = next((candidate for candidate in USES if USE_NAMES[candidate] == _text(form, "use")), None)
    model_id = _text(form, "model")
    if use is None or model_id is None:
        raise HTTPException(status_code=400)
    chosen_id = model_id or None
    view = settings.get()
    model = next((candidate for candidate in view.models if candidate.id == chosen_id), None)
    if chosen_id is not None and model is None:
        raise HTTPException(status_code=400)
    if use == ModelUse.EMBEDDING:
        test = await settings.select_for_embedding(chosen_id)
        if test is None:
            raise HTTPException(status_code=400)
        # "None" is never refused: only a model can be.
        if not test.success and model is not None:
            refusal = t("settings.choose.embeddingRefused", name=model.display_name, reason=embedding_failure(t, test))
            summary = ErrorSummary(t("settings.summary.notChosen"), [refusal], "use-embedding")
            return _render(request, _Page(view, summary=summary, open_use=use))
    elif not await settings.select(use, chosen_id):
        raise HTTPException(status_code=400)
    name = use_name(t, use)
    if model is None:
        return _back(t, "settings.notice.none", use=name.lower())
    return _back(t, "settings.notice.chosen", use=name, name=model.display_name)


async def _drop(request: Request, form: FormData, settings: SettingsService, t: Localizer) -> Response:
    view = settings.get()
    dropped = next((candidate for candidate in view.models if candidate.id == _text(form, "model")), None)
    if dropped is None or not await settings.drop(dropped.id):
        raise HTTPException(status_code=404)
    emptied = [use_name(t, use).lower() for use in USES if _chosen_id(view, use) == dropped.id]
    if emptied:
        return _back(t, "settings.notice.droppedChosen", name=dropped.display_name, uses=", ".join(emptied))
    return _back(t, "settings.notice.dropped", name=dropped.display_name)


async def _key(request: Request, form: FormData, settings: SettingsService, t: Localizer) -> Response:
    view = settings.get()
    account = next((candidate for candidate in view.accounts if candidate.id == _text(form, "id")), None)
    result = None if account is None else await settings.replace_key(account.id, _text(form, "apiKey"))
    if account is None or result is None:
        raise HTTPException(status_code=404)
    if result.succeeded:
        return _back(t, "settings.notice.keyReplaced", name=account.name)
    messages = [t("form.error.item", field=t("settings.add.apiKey"), message=field_problem(t, error)) for error in result.errors]
    if result.failure is not None:
        messages.append(failure_text(t, result.failure, result.http_status))
    field_id = f"key-{account.id}"
    field_message = field_problem(t, result.errors[0]) if result.errors else t("settings.check.key")
    page = _Page(
        settings.get(),
        field_errors={field_id: t("settings.error.prefix", message=field_message)},
        summary=ErrorSummary(t("settings.summary.keyKept"), messages, field_id),
        key_form_of=account.id,
    )
    return _render(request, page)


async def _delete(request: Request, form: FormData, settings: SettingsService, t: Localizer) -> Response:
    account_id = _text(form, "id")
    name = next((account.name for account in settings.get().accounts if account.id == account_id), None)
    if name is None or account_id is None or not await settings.delete_provider(account_id):
        raise HTTPException(status_code=404)
    return _back(t, "settings.notice.deleted", name=name)


def _free_name(view: SettingsView, name: str) -> str:
    """ "OpenRouter", then "OpenRouter 2": two providers cannot share a name."""
    taken = {account.name.casefold() for account in view.accounts}
    candidate, number = name, 2
    while candidate.casefold() in taken:
        candidate, number = f"{name} {number}", number + 1
    return candidate


def _refuse_connection(page: _Page, preset: ProviderPreset, result: ConnectResult, t: Localizer) -> None:
    """The errors beside their fields, and the summary at the top of the page. When the provider said no or did not answer, the
    field at fault is marked, if it is on the page."""
    field_errors: dict[str, str] = {}
    messages: list[str] = []
    for error in result.errors:
        if error.code == ProviderErrors.TOO_MANY:
            messages.append(t("settings.tooMany", max=ProviderLimits.MAX_PROVIDERS))
            continue
        message = field_problem(t, error)
        field_errors[FIELD_IDS.get(error.field, "add-key")] = t("settings.error.prefix", message=message)
        messages.append(t("form.error.item", field=t(LABELS.get(error.field, "settings.add.apiKey")), message=message))
    if result.failure is not None:
        messages.append(failure_text(t, result.failure, result.http_status))
        failure = result.failure
        if failure in (ConnectionFailure.UNREACHABLE, ConnectionFailure.INVALID_RESPONSE) and preset.asks_address:
            field_errors.setdefault("add-url", t("settings.error.prefix", message=t("settings.check.address")))
        elif failure == ConnectionFailure.KEY_REFUSED:
            field_errors.setdefault("add-key", t("settings.error.prefix", message=t("settings.check.key")))
    page.field_errors = field_errors
    first = next((field_id for field_id in ADD_FIELDS if field_id in field_errors), None)
    page.summary = ErrorSummary(t("settings.summary.notAdded"), messages, first)


_ACTIONS: tuple[tuple[str, Callable[[Request, FormData, SettingsService, Localizer], Awaitable[Response]]], ...] = (
    ("Connect", _connect),
    ("Select", _select),
    ("Drop", _drop),
    ("Key", _key),
    ("Delete", _delete),
)

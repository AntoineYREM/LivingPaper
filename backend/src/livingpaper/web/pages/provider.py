"""The page of a provider (Provider.cshtml in .NET): searching its models and keeping the ones the user likes. Everything is a form
or a link, so it works with no script; wwwroot/js/provider.js makes the search instant and keeps the page where it is. A change
that works goes back to the same search (POST, redirect, GET); what was done travels in a cookie."""

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from starlette.datastructures import FormData
from starlette.responses import RedirectResponse, Response

from livingpaper.application.connections import CatalogModel, ConnectionFailure
from livingpaper.application.model_search import ModelFilter, ModelSearchResult, find_models
from livingpaper.application.settings import SettingsFileError
from livingpaper.application.settings_service import KeepResult, ModelSummary, ProviderSummary, SettingsService
from livingpaper.domain.limits import ProviderLimits
from livingpaper.domain.providers import ModelUse, ProviderErrors
from livingpaper.web.error_summary import ErrorSummary
from livingpaper.web.llm_presenter import (
    abilities,
    context_size,
    embedding_failure,
    failure_text,
    field_problem,
    highlight,
    price,
    use_name,
)
from livingpaper.web.localization.localizer import Localizer
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import (
    PROVIDER_NOTICE,
    PROVIDER_WARNING,
    forget_text_notice,
    read_text_notice,
    set_text_notice,
)
from livingpaper.web.pages.common import is_handler, llm_settings_of
from livingpaper.web.templating import templates_of

router = APIRouter()

PAGE_SIZE = 30
MAX_QUERY = 100


@dataclass
class _Search:
    query: str = ""
    kind: ModelFilter = ModelFilter.ALL
    free: bool = False
    # How many times PAGE_SIZE models are shown.
    show: int = 1

    @classmethod
    def read(cls, q: str | None, kind: str | None, free: str | None, show: str | None) -> "_Search":
        query = (q or "").strip()[:MAX_QUERY]
        try:
            pages = int(show or "1")
        except ValueError:
            pages = 1
        found_kind = next((candidate for candidate in ModelFilter if candidate.value == kind), ModelFilter.ALL)
        return cls(query, found_kind, (free or "").lower() == "true", min(max(pages, 1), 100))

    def address(self, provider_id: str, show: int | None = None) -> str:
        """The address of the page with this search, and show changed when given."""
        values = []
        if self.query:
            values.append("q=" + quote(self.query, safe=""))
        if self.kind != ModelFilter.ALL:
            values.append("kind=" + self.kind.value)
        if self.free:
            values.append("free=true")
        pages = show if show is not None else self.show
        if pages > 1:
            values.append(f"show={pages}")
        return f"/settings/providers/{provider_id}" + ("?" + "&".join(values) if values else "")


@dataclass
class _Page:
    provider: ProviderSummary
    search: _Search
    list_failure: ConnectionFailure | None = None
    list_status: int | None = None
    found: ModelSearchResult = field(default_factory=lambda: ModelSearchResult([], 0))
    kept: list[ModelSummary] = field(default_factory=list)
    notice: str | None = None
    warning: str | None = None
    summary: ErrorSummary | None = None
    model_error: str | None = None
    typed_model: str | None = None


async def _load(settings: SettingsService, provider_id: str, search: _Search) -> _Page | None:
    listing = await settings.get_models(provider_id)
    if listing is None:
        return None
    kept = [model for model in settings.get().models if model.account_id == provider_id]
    found = find_models(listing.models, {model.model for model in kept}, search.query, search.kind, search.free)
    return _Page(listing.provider, search, listing.failure, listing.http_status, found, kept)


def _render(request: Request, page: _Page) -> Response:
    t = localizer_of(request)
    found, search = page.found, page.search
    shown = found.models[: search.show * PAGE_SIZE]
    unreadable = page.provider.key_unreadable
    no_list = not unreadable and page.list_failure == ConnectionFailure.NO_MODEL_LIST
    kept_by_model = {model.model: model for model in page.kept}

    def describe(item: CatalogModel) -> dict[str, Any]:
        name = item.label or item.id
        return {
            "item": item,
            "name": name,
            "kept": kept_by_model.get(item.id),
            "highlighted": highlight(name, search.query),
            "abilities": abilities(t, item.kind, item.context),
            "context": context_size(t, item.context),
            "price": price(t, item.kind, item.input_price, item.output_price),
        }

    context = {
        "page": page,
        "search": search,
        "filters": (("all", "provider.filter.all"), ("chat", "provider.filter.chat"), ("embedding", "provider.filter.embedding")),
        "unreadable": unreadable,
        "no_list": no_list,
        "failed": not unreadable and page.list_failure is not None and not no_list,
        "listed": not unreadable and page.list_failure is None,
        "failure": failure_text(t, page.list_failure, page.list_status),
        "shown": [describe(item) for item in shown],
        "total": len(found.models),
        "hidden": t("provider.hidden", count=found.hidden) if found.hidden > 0 else None,
        "rest": min(PAGE_SIZE, len(found.models) - len(shown)),
        "more_address": search.address(page.provider.id, search.show + 1),
    }
    return templates_of(request).response(request, "provider.html", context)


@router.get("/settings/providers/{provider_id}")
async def provider_page(
    request: Request,
    provider_id: str,
    q: str | None = None,
    kind: str | None = None,
    free: str | None = None,
    show: str | None = None,
) -> Response:
    t = localizer_of(request)
    try:
        page = await _load(llm_settings_of(request), provider_id, _Search.read(q, kind, free, show))
    except SettingsFileError:
        # The settings page says what is wrong with the file; this page does not repeat it.
        return RedirectResponse("/settings", status_code=302)
    if page is None:
        raise HTTPException(status_code=404)
    page.notice = read_text_notice(request, PROVIDER_NOTICE, t)
    page.warning = read_text_notice(request, PROVIDER_WARNING, t)
    response = _render(request, page)
    forget_text_notice(request, response, PROVIDER_NOTICE)
    forget_text_notice(request, response, PROVIDER_WARNING)
    return response


@router.post("/settings/providers/{provider_id}")
async def provider_post(request: Request, provider_id: str, handler: str | None = None) -> Response:
    form = await request.form()
    search = _Search.read(_text(form, "q"), _text(form, "kind"), _text(form, "free"), _text(form, "show"))
    settings = llm_settings_of(request)
    t = localizer_of(request)
    try:
        if is_handler(handler, "Keep"):
            return await _keep(request, settings, t, provider_id, search, await settings.keep(provider_id, _text(form, "model")))
        if is_handler(handler, "Type"):
            typed = _text(form, "model")
            result = await settings.keep_typed(provider_id, typed)
            return await _keep(request, settings, t, provider_id, _Search(), result, typed)
        if is_handler(handler, "Drop"):
            return await _drop(settings, t, provider_id, search, _text(form, "kept"))
        if is_handler(handler, "Refresh"):
            if await settings.get_models(provider_id, refresh=True) is None:
                raise HTTPException(status_code=404)
            return RedirectResponse(_Search().address(provider_id), status_code=302)
    except SettingsFileError:
        return RedirectResponse("/settings", status_code=302)
    raise HTTPException(status_code=400)


def _text(form: FormData, name: str) -> str | None:
    value = form.get(name)
    return value if isinstance(value, str) else None


async def _keep(
    request: Request,
    settings: SettingsService,
    t: Localizer,
    provider_id: str,
    search: _Search,
    result: KeepResult | None,
    typed: str | None = None,
) -> Response:
    """A model of the list (Keep), or one typed by hand for a provider with no list (Type, typed given)."""
    if result is None:
        raise HTTPException(status_code=404)
    if result.kept is not None:
        response = RedirectResponse(search.address(provider_id), status_code=302)
        _remember_kept(settings, t, result, response)
        return response
    page = await _load(settings, provider_id, search)
    if page is None:
        raise HTTPException(status_code=404)
    page.typed_model = typed
    _refuse(page, result, t, "typed-model" if typed is not None else None)
    return _render(request, page)


async def _drop(settings: SettingsService, t: Localizer, provider_id: str, search: _Search, kept: str | None) -> Response:
    model = next((m for m in settings.get().models if m.id == kept and m.account_id == provider_id), None)
    if model is None or not await settings.drop(model.id):
        raise HTTPException(status_code=404)
    response = RedirectResponse(search.address(provider_id), status_code=302)
    set_text_notice(response, PROVIDER_NOTICE, "provider.notice.removed", name=model.display_name)
    return response


def _remember_kept(settings: SettingsService, t: Localizer, result: KeepResult, response: Response) -> None:
    """What the page says once a model is kept: what it was chosen for, or why it was not for vectorization."""
    kept = result.kept
    if kept is None:
        return
    view = settings.get()
    chosen = (
        (ModelUse.ANALYSIS, view.analysis_model_id),
        (ModelUse.CHAT, view.chat_model_id),
        (ModelUse.EMBEDDING, view.embedding_model_id),
    )
    uses = [use_name(t, use).lower() for use, model_id in chosen if model_id == kept.id]
    if uses:
        set_text_notice(response, PROVIDER_NOTICE, "provider.notice.keptAndChosen", name=kept.display_name, uses=", ".join(uses))
    else:
        set_text_notice(response, PROVIDER_NOTICE, "provider.notice.kept", name=kept.display_name)
    if result.connection is not None and not result.connection.success:
        reason = embedding_failure(t, result.connection)
        set_text_notice(response, PROVIDER_WARNING, "settings.choose.embeddingRefused", name=kept.display_name, reason=reason)


def _refuse(page: _Page, result: KeepResult, t: Localizer, field_id: str | None) -> None:
    messages: list[str] = []
    for error in result.errors:
        if error.code == ProviderErrors.TOO_MANY:
            messages.append(t("settings.tooManyModels", max=ProviderLimits.MAX_MODELS))
        else:
            problem = field_problem(t, error)
            page.model_error = t("settings.error.prefix", message=problem)
            messages.append(t("form.error.item", field=t("settings.add.model"), message=problem))
    connection = result.connection
    if connection is not None and not connection.success:
        messages.append(failure_text(t, connection.failure, connection.http_status, connection.detail))
        if field_id is not None and connection.failure == ConnectionFailure.MODEL_UNKNOWN:
            page.model_error = t("settings.error.prefix", message=t("settings.check.model"))
    page.summary = ErrorSummary(t("provider.summary.notKept"), messages, field_id if page.model_error else None)

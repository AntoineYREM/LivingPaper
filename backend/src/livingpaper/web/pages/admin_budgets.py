"""The admin pages of the budgets, the prices and the spending of platform mode."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.application.budgets import parse_money, parse_rate
from livingpaper.application.settings import SettingsFileError
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.common import is_handler, llm_settings_of
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/admin/budgets")
def budgets_page(request: Request) -> Response:
    _platform_only(request)
    return _budgets(request, None)


@router.post("/admin/budgets")
async def budgets_post(request: Request, handler: str | None = None) -> Response:
    _platform_only(request)
    form = await request.form()
    t = localizer_of(request)
    budgets = request.app.state.budgets
    budgets.clock = request.app.state.clock
    if is_handler(handler, "Limits"):
        site = parse_money(str(form.get("site") or ""))
        visitor = parse_money(str(form.get("visitor") or ""))
        rate = parse_rate(str(form.get("rate") or ""))
        if site is None or visitor is None or rate is None or not budgets.save_limits(site, visitor, rate):
            return _budgets(request, t("admin.budgets.error.limits"))
        return RedirectResponse("/admin/budgets", status_code=302)
    if is_handler(handler, "Prices"):
        model_id = str(form.get("model") or "")
        input_price = parse_money(str(form.get("input") or ""))
        output_raw = str(form.get("output") or "").strip()
        output_price = parse_money(output_raw) if output_raw else input_price
        if input_price is None or output_price is None:
            return _budgets(request, t("admin.budgets.error.prices"))
        saved = await llm_settings_of(request).set_prices(model_id, input_price, output_price)
        if not saved:
            return _budgets(request, t("admin.budgets.error.prices"))
        request.app.state.platform_offer.forget_missing_models()
        return RedirectResponse("/admin/budgets", status_code=302)
    raise HTTPException(status_code=400)


@router.get("/admin/spending")
def spending_page(request: Request) -> Response:
    _platform_only(request)
    budgets = request.app.state.budgets
    budgets.clock = request.app.state.clock
    return templates_of(request).response(
        request,
        "admin_spending.html",
        {
            "today": budgets.today(),
            "days": budgets.by_day(),
            "visitors": budgets.by_visitor(),
        },
    )


def _platform_only(request: Request) -> None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)


def _budgets(request: Request, error: str | None) -> Response:
    budgets = request.app.state.budgets
    budgets.clock = request.app.state.clock
    models: list[Any] = []
    try:
        models = list(llm_settings_of(request).get().models)
    except SettingsFileError:
        models = []
    limits = budgets.limits()
    return templates_of(request).response(
        request,
        "admin_budgets.html",
        {
            "error": error,
            "site_budget": str(limits.site_per_day),
            "visitor_budget": str(limits.visitor_per_day),
            "messages_per_hour": str(limits.messages_per_hour),
            "models": models,
        },
    )

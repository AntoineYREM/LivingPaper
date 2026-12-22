"""Dates of the pages of platform mode: the hour of Paris, as the budgets count their days, written the way the language does."""

from datetime import UTC, date, datetime

from jinja2 import pass_context
from jinja2.runtime import Context

from livingpaper.domain.costs import PARIS
from livingpaper.web.localization.localizer import Localizer


def day_text(day: date, t: Localizer) -> str:
    """22 December 2026; 22 décembre 2026, and 1er for the first."""
    month = t("date.months").split(",")[day.month - 1]
    number = t("date.first") if day.day == 1 else str(day.day)
    return t("date.day", day=number, month=month, year=str(day.year))


def paris_text(moment: datetime, t: Localizer) -> str:
    local = (moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)).astimezone(PARIS)
    return t("date.moment", day=day_text(local.date(), t), time=local.strftime("%H:%M"))


@pass_context
def paris_filter(context: Context, moment: datetime) -> str:
    return paris_text(moment, context["t"])


@pass_context
def day_filter(context: Context, day: str) -> str:
    """day: as the costs keep it, 2026-12-22."""
    return day_text(date.fromisoformat(day), context["t"])

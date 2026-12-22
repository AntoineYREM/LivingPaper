"""Dates of the pages of platform mode: the hour of Paris, as the budgets count their days."""

from datetime import UTC, datetime

from livingpaper.domain.costs import PARIS


def paris_stamp(moment: datetime) -> str:
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return aware.astimezone(PARIS).strftime("%Y-%m-%d %H:%M")

"""Amounts of money as a person reads them. The prices of the models give costs like 0.000184: the pages say "less than $0.01"."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from jinja2 import pass_context
from jinja2.runtime import Context

from livingpaper.web.localization.localizer import DECIMAL_SEPARATORS, Localizer

CENT = Decimal("0.01")


def money(amount: Decimal, t: Localizer) -> str:
    if 0 < amount < CENT:
        return t("money.lessThan", amount=money(CENT, t))
    figures = f"{amount.quantize(CENT, ROUND_HALF_UP)}".replace(".", DECIMAL_SEPARATORS[t.language])
    return t("money.usd", amount=figures)


@pass_context
def money_filter(context: Context, amount: Any) -> str:
    return money(Decimal(amount), context["t"])

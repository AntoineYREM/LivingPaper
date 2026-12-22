"""The cost of a call to a model, and the Paris day a budget counts in. Prices are dollars for a million tokens."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class CostLine:
    """The cost of one call. Never the text of a message."""

    at: datetime
    day: str
    visitor_id: str
    ip_hash: str
    kind: str
    model_id: str
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    cost: Decimal
    class_id: str | None = None


def call_cost(
    input_tokens: int,
    output_tokens: int,
    input_price: Decimal | None,
    output_price: Decimal | None,
    cached_input_tokens: int = 0,
) -> Decimal | None:
    """The tokens at the price of the model. Cached input is billed at the input price: kept models have no cache price.
    None when a needed price is missing: a cost is never guessed."""
    if input_price is None:
        return None
    if output_tokens and output_price is None:
        return None
    if min(input_tokens, output_tokens, cached_input_tokens) < 0:
        raise ValueError("A token count is never negative.")
    output = output_price if output_price is not None else Decimal(0)
    return (Decimal(input_tokens) * input_price + Decimal(output_tokens) * output) / MILLION


def paris_day(moment: datetime) -> str:
    """The calendar day in Europe/Paris, as YYYY-MM-DD. A day of the budgets starts at midnight there."""
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return aware.astimezone(PARIS).date().isoformat()


def paris_month(moment: datetime) -> str:
    """The calendar month in Europe/Paris, as YYYY-MM. A month of the class budgets starts on the 1st there."""
    return paris_day(moment)[:7]


def tokens_from_letters(letters: int) -> int:
    """When a provider reports no tokens: about four letters a token, and at least one token for any text."""
    if letters <= 0:
        return 0
    return max(1, (letters + 3) // 4)


def visitor_spent(by_visitor: Decimal, by_ip: Decimal) -> Decimal:
    """The visitor budget counts the larger of the two: clearing cookies gives no new budget."""
    return by_visitor if by_visitor >= by_ip else by_ip


def priced(input_price: Decimal | None, output_price: Decimal | None, embedding: bool = False) -> bool:
    """A chat model needs both prices; an embedding model needs its input price. Zero is a price (a free model)."""
    if input_price is None or input_price < 0:
        return False
    if embedding:
        return True
    return output_price is not None and output_price >= 0

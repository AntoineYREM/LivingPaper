"""The cost of a call, from the tokens the provider reports and the price of the model (dollars per million tokens)."""

from datetime import UTC, datetime
from decimal import Decimal

from livingpaper.domain.costs import call_cost, paris_day, tokens_from_letters, visitor_spent


def test_the_cost_is_the_tokens_at_the_price_of_the_model() -> None:
    cost = call_cost(1_000_000, 500_000, Decimal("0.25"), Decimal("2"))

    assert cost == Decimal("1.25")


def test_cached_input_is_billed_at_the_input_price() -> None:
    cost = call_cost(100, 0, Decimal("1"), Decimal("2"), cached_input_tokens=40)

    assert cost == Decimal("0.0001")


def test_a_model_without_a_price_has_no_cost() -> None:
    assert call_cost(10, 4, None, Decimal("1")) is None
    assert call_cost(10, 4, Decimal("1"), None) is None


def test_a_day_starts_at_midnight_europe_paris() -> None:
    before = datetime(2026, 6, 1, 21, 59, tzinfo=UTC)
    after = datetime(2026, 6, 1, 22, 0, tzinfo=UTC)

    assert paris_day(before) == "2026-06-01"
    assert paris_day(after) == "2026-06-02"


def test_the_visitor_count_is_the_larger_of_visitor_id_and_ip_hash() -> None:
    assert visitor_spent(Decimal("0.02"), Decimal("0.04")) == Decimal("0.04")
    assert visitor_spent(Decimal("0.05"), Decimal("0.01")) == Decimal("0.05")


def test_missing_usage_is_estimated_from_the_length_of_the_text() -> None:
    assert tokens_from_letters(0) == 0
    assert tokens_from_letters(1) == 1
    assert tokens_from_letters(8) == 2

"""Budgets, the rate limit and the spending of a visitor, with a fake clock and stores in memory."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from livingpaper.application.budgets import (
    DEFAULT_RATE_LIMIT,
    DEFAULT_SITE_BUDGET,
    DEFAULT_VISITOR_BUDGET,
    BudgetService,
    MemoryBudgetStore,
)
from livingpaper.application.clock import Clock
from livingpaper.domain.costs import CostLine


class FrozenClock:
    def __init__(self) -> None:
        self._now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, **delta: float) -> None:
        self._now = self._now + timedelta(**delta)


def service(clock: Clock | None = None) -> tuple[BudgetService, MemoryBudgetStore, FrozenClock]:
    frozen = clock if isinstance(clock, FrozenClock) else FrozenClock()
    store = MemoryBudgetStore()
    return BudgetService(store, frozen), store, frozen


def line(
    visitor: str,
    ip_hash: str,
    cost: str,
    day: str = "2026-06-01",
    kind: str = "reply",
) -> CostLine:
    return CostLine(
        at=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        day=day,
        visitor_id=visitor,
        ip_hash=ip_hash,
        kind=kind,
        model_id="m" * 32,
        input_tokens=10,
        cached_input_tokens=0,
        output_tokens=4,
        cost=Decimal(cost),
    )


def test_the_default_budgets_are_one_dollar_for_the_site_and_five_cents_per_visitor() -> None:
    budgets, _, _ = service()

    limits = budgets.limits()

    assert limits.site_per_day == DEFAULT_SITE_BUDGET == Decimal("1")
    assert limits.visitor_per_day == DEFAULT_VISITOR_BUDGET == Decimal("0.05")
    assert limits.messages_per_hour == DEFAULT_RATE_LIMIT == 60


def test_a_message_is_allowed_while_the_budget_is_not_spent() -> None:
    budgets, store, _ = service()
    store.add_line(line("visitor-a", "ip-a", "0.04"))

    assert budgets.may_start("visitor-a", "ip-a") is None


def test_the_visitor_budget_uses_the_larger_of_visitor_id_and_ip_hash() -> None:
    budgets, store, _ = service()
    store.add_line(line("visitor-a", "ip-a", "0.02"))
    store.add_line(line("visitor-b", "ip-a", "0.04"))

    refused = budgets.may_start("visitor-a", "ip-a")

    assert refused == "visitor"


def test_clearing_the_cookie_gives_no_new_budget_when_the_ip_is_spent() -> None:
    budgets, store, _ = service()
    store.add_line(line("old-cookie", "same-ip", "0.05"))

    refused = budgets.may_start("new-cookie", "same-ip")

    assert refused == "visitor"


def test_the_site_budget_stops_every_visitor() -> None:
    budgets, store, _ = service()
    store.add_line(line("visitor-a", "ip-a", "1"))

    assert budgets.may_start("visitor-b", "ip-b") == "site"


def test_a_started_message_is_finished_even_when_its_cost_passes_the_budget() -> None:
    budgets, store, _ = service()
    store.add_line(line("visitor-a", "ip-a", "0.04"))
    assert budgets.may_start("visitor-a", "ip-a") is None
    store.add_line(line("visitor-a", "ip-a", "0.03"))

    assert budgets.may_start("visitor-a", "ip-a") == "visitor"
    spending = budgets.today()
    assert spending.cost == Decimal("0.07")


def test_budgets_reset_at_midnight_europe_paris() -> None:
    clock = FrozenClock()
    clock._now = datetime(2026, 6, 1, 21, 0, tzinfo=UTC)
    budgets, store, _ = service(clock)
    store.add_line(line("visitor-a", "ip-a", "0.05", day="2026-06-01"))
    assert budgets.may_start("visitor-a", "ip-a") == "visitor"

    clock.advance(hours=2)

    assert budgets.may_start("visitor-a", "ip-a") is None


def test_the_sixty_first_message_of_an_hour_is_refused() -> None:
    budgets, _, _ = service()
    for _ in range(60):
        assert budgets.allow_message("ip-a") is True
        budgets.record_message("ip-a")

    assert budgets.allow_message("ip-a") is False


def test_the_rate_limit_is_editable() -> None:
    budgets, _, _ = service()
    budgets.save_limits(site_per_day=Decimal("1"), visitor_per_day=Decimal("0.05"), messages_per_hour=2)
    budgets.record_message("ip-a")
    budgets.record_message("ip-a")

    assert budgets.allow_message("ip-a") is False


def test_ip_hashes_older_than_thirty_days_are_deleted() -> None:
    budgets, store, clock = service()
    budgets.remember_ip("ip-old")
    clock.advance(days=31)
    budgets.remember_ip("ip-new")

    budgets.forget_old_ips()

    assert store.ip_hashes() == {"ip-new"}


def test_rate_hits_older_than_one_hour_are_deleted_even_when_the_ip_is_still_active() -> None:
    budgets, store, clock = service()
    budgets.record_message("ip-a")
    clock.advance(hours=2)
    budgets.record_message("ip-a")

    budgets.forget_old_ips()

    assert store.messages_since("ip-a", clock.now() - timedelta(days=1)) == 1
    assert store.ip_hashes() == {"ip-a"}


def test_only_one_reply_is_in_flight_per_visitor() -> None:
    budgets, _, _ = service()

    assert budgets.begin_reply("visitor-a", "ip-a") is True
    assert budgets.begin_reply("visitor-a", "ip-a") is False
    budgets.end_reply("visitor-a", "ip-a")
    assert budgets.begin_reply("visitor-a", "ip-a") is True


def test_a_school_address_may_have_a_few_replies_in_flight() -> None:
    budgets, _, _ = service()
    for index in range(4):
        assert budgets.begin_reply(f"visitor-{index}", "school") is True

    assert budgets.begin_reply("visitor-4", "school") is False
    budgets.end_reply("visitor-0", "school")
    assert budgets.begin_reply("visitor-4", "school") is True


def test_the_spending_page_shows_today_each_day_and_each_visitor() -> None:
    budgets, store, _ = service()
    store.add_line(line("visitor-a", "ip-a", "0.01", day="2026-06-01"))
    store.add_line(line("visitor-a", "ip-a", "0.02", day="2026-06-01", kind="search"))
    store.add_line(line("visitor-b", "ip-b", "0.03", day="2026-05-31"))
    store.add_line(line("visitor-c", "ip-c", "0.05", day="2026-05-02"))

    today = budgets.today()
    days, visitors = budgets.recent()

    assert today.cost == Decimal("0.03")
    assert {row.day: row.cost for row in days} == {"2026-06-01": Decimal("0.03"), "2026-05-31": Decimal("0.03")}
    assert {row.visitor_id: row.cost for row in visitors} == {"visitor-a": Decimal("0.03"), "visitor-b": Decimal("0.03")}

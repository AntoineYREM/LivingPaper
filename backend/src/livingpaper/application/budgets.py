"""The budgets of platform mode, the rate limit of the public chat, and the spending the admin reads.

The cost of each call is stored without the text of the message. A budget is checked before a message; a message that starts
is finished. Days start at midnight, Europe/Paris. Personal mode never calls this."""

import threading
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Protocol

from livingpaper.application.clock import Clock
from livingpaper.domain.classes import DEFAULT_CLASSES_PER_TEACHER, DEFAULT_STUDENTS_PER_CLASS
from livingpaper.domain.costs import CostLine, paris_day, paris_month, visitor_spent

DEFAULT_SITE_BUDGET = Decimal("1")
DEFAULT_VISITOR_BUDGET = Decimal("0.05")
DEFAULT_CLASS_BUDGET = Decimal("2")
DEFAULT_ALL_CLASSES_BUDGET = Decimal("20")
DEFAULT_RATE_LIMIT = 60
IP_KEEP = timedelta(days=30)
HOUR = timedelta(hours=1)
# What the spending page shows.
DAYS_SHOWN = 30
VISITORS_SHOWN = 20
# One reply at a time for a visitor; a school shares one address, so a few replies may run together.
IN_FLIGHT_PER_IP = 4

SITE_KEY = "site_per_day"
VISITOR_KEY = "visitor_per_day"
RATE_KEY = "messages_per_hour"
CLASS_KEY = "class_per_month"
ALL_CLASSES_KEY = "all_classes_per_month"
CLASSES_PER_TEACHER_KEY = "classes_per_teacher"
STUDENTS_PER_CLASS_KEY = "students_per_class"


@dataclass(frozen=True)
class BudgetLimits:
    site_per_day: Decimal
    visitor_per_day: Decimal
    messages_per_hour: int


@dataclass(frozen=True)
class ClassBudgetLimits:
    class_per_month: Decimal
    all_classes_per_month: Decimal
    classes_per_teacher: int
    students_per_class: int


@dataclass(frozen=True)
class DaySpending:
    day: str
    cost: Decimal


@dataclass(frozen=True)
class VisitorSpending:
    visitor_id: str
    cost: Decimal


class BudgetStore(Protocol):
    def limits(self) -> dict[str, str]: ...

    def save_limits(self, values: dict[str, str]) -> None: ...

    def add_line(self, line: CostLine) -> None: ...

    def lines(self) -> list[CostLine]: ...

    def public_costs_since(self, day: str) -> list[tuple[str, str, Decimal]]:
        """Day, visitor and cost of each call of the public chat, from that day on."""
        ...

    def spent_on(self, day: str) -> Decimal: ...

    def spent_by_visitor(self, day: str, visitor_id: str) -> Decimal: ...

    def spent_by_ip(self, day: str, ip_hash: str) -> Decimal: ...

    def spent_by_class(self, month: str, class_id: str) -> Decimal: ...

    def spent_by_all_classes(self, month: str) -> Decimal: ...

    def record_message(self, ip_hash: str, at: datetime) -> None: ...

    def messages_since(self, ip_hash: str, since: datetime) -> int: ...

    def remember_ip(self, ip_hash: str, at: datetime) -> None: ...

    def forget_ips_before(self, cutoff: datetime) -> None: ...

    def forget_hits_before(self, cutoff: datetime) -> None: ...

    def ip_hashes(self) -> set[str]: ...

    def visitor_has_messaged(self, visitor_id: str) -> bool: ...

    def remember_visitor(self, visitor_id: str, at: datetime) -> None: ...


class MemoryBudgetStore:
    def __init__(self) -> None:
        self._limits: dict[str, str] = {}
        self._lines: list[CostLine] = []
        self._hits: list[tuple[str, datetime]] = []
        self._ips: dict[str, datetime] = {}
        self._visitors: set[str] = set()

    def limits(self) -> dict[str, str]:
        return dict(self._limits)

    def save_limits(self, values: dict[str, str]) -> None:
        self._limits.update(values)

    def add_line(self, line: CostLine) -> None:
        self._lines.append(line)

    def lines(self) -> list[CostLine]:
        return list(self._lines)

    def public_costs_since(self, day: str) -> list[tuple[str, str, Decimal]]:
        return [(line.day, line.visitor_id, line.cost) for line in self._lines if line.day >= day and not line.class_id]

    def spent_on(self, day: str) -> Decimal:
        return sum((line.cost for line in self._lines if line.day == day and not line.class_id), Decimal(0))

    def spent_by_visitor(self, day: str, visitor_id: str) -> Decimal:
        return sum(
            (line.cost for line in self._lines if line.day == day and line.visitor_id == visitor_id and not line.class_id),
            Decimal(0),
        )

    def spent_by_ip(self, day: str, ip_hash: str) -> Decimal:
        return sum(
            (line.cost for line in self._lines if line.day == day and line.ip_hash == ip_hash and not line.class_id),
            Decimal(0),
        )

    def spent_by_class(self, month: str, class_id: str) -> Decimal:
        return sum((line.cost for line in self._lines if line.class_id == class_id and line.day.startswith(month)), Decimal(0))

    def spent_by_all_classes(self, month: str) -> Decimal:
        return sum((line.cost for line in self._lines if line.class_id and line.day.startswith(month)), Decimal(0))

    def record_message(self, ip_hash: str, at: datetime) -> None:
        self._hits.append((ip_hash, at))

    def messages_since(self, ip_hash: str, since: datetime) -> int:
        return sum(1 for stored, at in self._hits if stored == ip_hash and at >= since)

    def remember_ip(self, ip_hash: str, at: datetime) -> None:
        self._ips[ip_hash] = at

    def forget_ips_before(self, cutoff: datetime) -> None:
        self._ips = {key: at for key, at in self._ips.items() if at >= cutoff}
        self._lines = [line if line.at >= cutoff else replace(line, ip_hash="") for line in self._lines]

    def forget_hits_before(self, cutoff: datetime) -> None:
        self._hits = [(ip_hash, at) for ip_hash, at in self._hits if at >= cutoff]

    def ip_hashes(self) -> set[str]:
        return set(self._ips)

    def visitor_has_messaged(self, visitor_id: str) -> bool:
        return visitor_id in self._visitors or any(line.visitor_id == visitor_id for line in self._lines)

    def remember_visitor(self, visitor_id: str, at: datetime) -> None:
        self._visitors.add(visitor_id)
        _ = at


class BudgetService:
    def __init__(self, store: BudgetStore, clock: Clock) -> None:
        self.store = store
        self.clock = clock
        self._flight_lock = threading.Lock()
        self._in_flight_visitors: set[str] = set()
        self._in_flight_ips: dict[str, int] = {}

    def limits(self) -> BudgetLimits:
        stored = self.store.limits()
        return BudgetLimits(
            site_per_day=_money(stored.get(SITE_KEY), DEFAULT_SITE_BUDGET),
            visitor_per_day=_money(stored.get(VISITOR_KEY), DEFAULT_VISITOR_BUDGET),
            messages_per_hour=_whole(stored.get(RATE_KEY), DEFAULT_RATE_LIMIT),
        )

    def save_limits(self, site_per_day: Decimal, visitor_per_day: Decimal, messages_per_hour: int) -> bool:
        if site_per_day < 0 or visitor_per_day < 0 or messages_per_hour < 1:
            return False
        self.store.save_limits(
            {
                SITE_KEY: str(site_per_day),
                VISITOR_KEY: str(visitor_per_day),
                RATE_KEY: str(messages_per_hour),
            }
        )
        return True

    def class_limits(self) -> ClassBudgetLimits:
        stored = self.store.limits()
        return ClassBudgetLimits(
            class_per_month=_money(stored.get(CLASS_KEY), DEFAULT_CLASS_BUDGET),
            all_classes_per_month=_money(stored.get(ALL_CLASSES_KEY), DEFAULT_ALL_CLASSES_BUDGET),
            classes_per_teacher=_whole(stored.get(CLASSES_PER_TEACHER_KEY), DEFAULT_CLASSES_PER_TEACHER),
            students_per_class=_whole(stored.get(STUDENTS_PER_CLASS_KEY), DEFAULT_STUDENTS_PER_CLASS),
        )

    def save_class_limits(
        self,
        class_per_month: Decimal,
        all_classes_per_month: Decimal,
        classes_per_teacher: int,
        students_per_class: int,
    ) -> bool:
        if class_per_month < 0 or all_classes_per_month < 0 or classes_per_teacher < 1 or students_per_class < 1:
            return False
        self.store.save_limits(
            {
                CLASS_KEY: str(class_per_month),
                ALL_CLASSES_KEY: str(all_classes_per_month),
                CLASSES_PER_TEACHER_KEY: str(classes_per_teacher),
                STUDENTS_PER_CLASS_KEY: str(students_per_class),
            }
        )
        return True

    def today(self) -> DaySpending:
        day = paris_day(self.clock.now())
        return DaySpending(day, self.store.spent_on(day))

    def recent(self) -> tuple[list[DaySpending], list[VisitorSpending]]:
        """The last 30 days of the public chat, the newest first, and the visitors who cost the most in that time."""
        first = paris_day(self.clock.now() - timedelta(days=DAYS_SHOWN - 1))
        days: dict[str, Decimal] = {}
        visitors: dict[str, Decimal] = {}
        for day, visitor, cost in self.store.public_costs_since(first):
            days[day] = days.get(day, Decimal(0)) + cost
            visitors[visitor] = visitors.get(visitor, Decimal(0)) + cost
        most = sorted(visitors.items(), key=lambda item: (-item[1], item[0]))[:VISITORS_SHOWN]
        return [DaySpending(day, days[day]) for day in sorted(days, reverse=True)], [VisitorSpending(*item) for item in most]

    def may_start(self, visitor_id: str, ip_hash: str) -> str | None:
        """None when a message may start; "site" or "visitor" when that budget is spent."""
        day = paris_day(self.clock.now())
        limits = self.limits()
        if self.store.spent_on(day) >= limits.site_per_day:
            return "site"
        spent = visitor_spent(self.store.spent_by_visitor(day, visitor_id), self.store.spent_by_ip(day, ip_hash))
        if spent >= limits.visitor_per_day:
            return "visitor"
        return None

    def allow_message(self, ip_hash: str) -> bool:
        since = self.clock.now() - HOUR
        return self.store.messages_since(ip_hash, since) < self.limits().messages_per_hour

    def record_message(self, ip_hash: str) -> None:
        now = self.clock.now()
        self.store.record_message(ip_hash, now)
        self.store.remember_ip(ip_hash, now)

    def remember_ip(self, ip_hash: str) -> None:
        self.store.remember_ip(ip_hash, self.clock.now())

    def forget_old_ips(self) -> None:
        now = self.clock.now()
        self.store.forget_hits_before(now - HOUR)
        self.store.forget_ips_before(now - IP_KEEP)

    def begin_reply(self, visitor_id: str, ip_hash: str) -> bool:
        """True when this visitor and this address may start a reply. One reply per visitor; a few per address."""
        with self._flight_lock:
            if visitor_id in self._in_flight_visitors:
                return False
            if self._in_flight_ips.get(ip_hash, 0) >= IN_FLIGHT_PER_IP:
                return False
            self._in_flight_visitors.add(visitor_id)
            self._in_flight_ips[ip_hash] = self._in_flight_ips.get(ip_hash, 0) + 1
            return True

    def end_reply(self, visitor_id: str, ip_hash: str) -> None:
        with self._flight_lock:
            if visitor_id not in self._in_flight_visitors:
                return
            self._in_flight_visitors.discard(visitor_id)
            left = self._in_flight_ips.get(ip_hash, 0) - 1
            if left <= 0:
                self._in_flight_ips.pop(ip_hash, None)
            else:
                self._in_flight_ips[ip_hash] = left

    def first_message(self, visitor_id: str) -> bool:
        return not self.store.visitor_has_messaged(visitor_id)

    def remember_visitor(self, visitor_id: str) -> None:
        self.store.remember_visitor(visitor_id, self.clock.now())

    def add_line(self, line: CostLine) -> None:
        self.store.add_line(line)

    def add_class_line(self, class_id: str, cost: Decimal, at: datetime | None = None) -> None:
        moment = at or self.clock.now()
        self.store.add_line(
            CostLine(
                at=moment,
                day=paris_day(moment),
                visitor_id="",
                ip_hash="",
                kind="class",
                model_id="",
                input_tokens=0,
                cached_input_tokens=0,
                output_tokens=0,
                cost=cost,
                class_id=class_id,
            )
        )

    def spent_by_class(self, class_id: str, month: str | None = None) -> Decimal:
        return self.store.spent_by_class(month or paris_month(self.clock.now()), class_id)

    def spent_all_classes(self, month: str | None = None) -> Decimal:
        return self.store.spent_by_all_classes(month or paris_month(self.clock.now()))


def parse_money(text: str) -> Decimal | None:
    try:
        value = Decimal(text.strip().replace(",", "."))
    except (InvalidOperation, AttributeError):
        return None
    if not value.is_finite() or value < 0:
        return None
    return value


def parse_rate(text: str) -> int | None:
    if not (text.strip().isascii() and text.strip().isdigit()):
        return None
    value = int(text.strip())
    return value if value >= 1 else None


def _money(raw: str | None, default: Decimal) -> Decimal:
    if raw is None:
        return default
    parsed = parse_money(raw)
    return default if parsed is None else parsed


def _whole(raw: str | None, default: int) -> int:
    if raw is None or not raw.isdigit():
        return default
    value = int(raw)
    return default if value < 1 else value

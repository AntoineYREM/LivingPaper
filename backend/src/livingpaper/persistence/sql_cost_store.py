"""Cost lines, budget limits, rate hits and IP hashes in the database. Never a message text."""

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.domain.costs import CostLine
from livingpaper.persistence.sql_dates import read_date, store_date


class SqlCostStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def limits(self) -> dict[str, str]:
        with self._sessions() as session:
            return {row[0]: row[1] for row in session.execute(text("SELECT name, value FROM budget_setting"))}

    def save_limits(self, values: dict[str, str]) -> None:
        with self._sessions() as session:
            for name, value in values.items():
                existing = session.execute(text("SELECT name FROM budget_setting WHERE name = :name"), {"name": name}).first()
                if existing is None:
                    session.execute(
                        text("INSERT INTO budget_setting (name, value) VALUES (:name, :value)"),
                        {"name": name, "value": value},
                    )
                else:
                    session.execute(
                        text("UPDATE budget_setting SET value = :value WHERE name = :name"),
                        {"name": name, "value": value},
                    )
            session.commit()

    def add_line(self, line: CostLine) -> None:
        with self._sessions() as session:
            session.execute(
                text(
                    "INSERT INTO cost_line (at, day, visitor_id, ip_hash, kind, model_id, input_tokens, "
                    "cached_input_tokens, output_tokens, cost, class_id) VALUES (:at, :day, :visitor_id, :ip_hash, :kind, "
                    ":model_id, :input_tokens, :cached_input_tokens, :output_tokens, :cost, :class_id)"
                ),
                {
                    "at": store_date(line.at),
                    "day": line.day,
                    "visitor_id": line.visitor_id,
                    "ip_hash": line.ip_hash,
                    "kind": line.kind,
                    "model_id": line.model_id,
                    "input_tokens": line.input_tokens,
                    "cached_input_tokens": line.cached_input_tokens,
                    "output_tokens": line.output_tokens,
                    "cost": str(line.cost),
                    "class_id": line.class_id,
                },
            )
            session.commit()

    def lines(self) -> list[CostLine]:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT at, day, visitor_id, ip_hash, kind, model_id, input_tokens, cached_input_tokens, "
                    "output_tokens, cost, class_id FROM cost_line ORDER BY id"
                )
            )
            return [
                CostLine(
                    at=read_date(row[0]),
                    day=row[1],
                    visitor_id=row[2],
                    ip_hash=row[3],
                    kind=row[4],
                    model_id=row[5],
                    input_tokens=int(row[6]),
                    cached_input_tokens=int(row[7]),
                    output_tokens=int(row[8]),
                    cost=Decimal(str(row[9])),
                    class_id=None if row[10] is None else str(row[10]),
                )
                for row in rows
            ]

    def public_costs_since(self, day: str) -> list[tuple[str, str, Decimal]]:
        with self._sessions() as session:
            rows = session.execute(
                text("SELECT day, visitor_id, cost FROM cost_line WHERE day >= :day AND (class_id IS NULL OR class_id = '')"),
                {"day": day},
            )
            return [(str(row[0]), str(row[1]), Decimal(str(row[2]))) for row in rows]

    def spent_on(self, day: str) -> Decimal:
        with self._sessions() as session:
            rows = session.execute(
                text("SELECT cost FROM cost_line WHERE day = :day AND (class_id IS NULL OR class_id = '')"), {"day": day}
            )
            return _total(rows)

    def spent_by_visitor(self, day: str, visitor_id: str) -> Decimal:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT cost FROM cost_line WHERE day = :day AND visitor_id = :visitor_id "
                    "AND (class_id IS NULL OR class_id = '')"
                ),
                {"day": day, "visitor_id": visitor_id},
            )
            return _total(rows)

    def spent_by_ip(self, day: str, ip_hash: str) -> Decimal:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT cost FROM cost_line WHERE day = :day AND ip_hash = :ip_hash AND (class_id IS NULL OR class_id = '')"
                ),
                {"day": day, "ip_hash": ip_hash},
            )
            return _total(rows)

    def spent_by_class(self, month: str, class_id: str) -> Decimal:
        with self._sessions() as session:
            rows = session.execute(
                text("SELECT cost FROM cost_line WHERE day LIKE :month AND class_id = :class_id"),
                {"month": f"{month}-%", "class_id": class_id},
            )
            return _total(rows)

    def spent_by_all_classes(self, month: str) -> Decimal:
        with self._sessions() as session:
            rows = session.execute(
                text("SELECT cost FROM cost_line WHERE day LIKE :month AND class_id IS NOT NULL AND class_id <> ''"),
                {"month": f"{month}-%"},
            )
            return _total(rows)

    def record_message(self, ip_hash: str, at: datetime) -> None:
        with self._sessions() as session:
            session.execute(
                text("INSERT INTO rate_hit (ip_hash, at) VALUES (:ip_hash, :at)"),
                {"ip_hash": ip_hash, "at": store_date(at)},
            )
            session.commit()

    def messages_since(self, ip_hash: str, since: datetime) -> int:
        with self._sessions() as session:
            found = session.execute(
                text("SELECT COUNT(*) FROM rate_hit WHERE ip_hash = :ip_hash AND at >= :since"),
                {"ip_hash": ip_hash, "since": store_date(since)},
            )
            return int(found.scalar_one())

    def remember_ip(self, ip_hash: str, at: datetime) -> None:
        with self._sessions() as session:
            existing = session.execute(text("SELECT ip_hash FROM ip_seen WHERE ip_hash = :ip_hash"), {"ip_hash": ip_hash}).first()
            if existing is None:
                session.execute(
                    text("INSERT INTO ip_seen (ip_hash, last_seen) VALUES (:ip_hash, :last_seen)"),
                    {"ip_hash": ip_hash, "last_seen": store_date(at)},
                )
            else:
                session.execute(
                    text("UPDATE ip_seen SET last_seen = :last_seen WHERE ip_hash = :ip_hash"),
                    {"ip_hash": ip_hash, "last_seen": store_date(at)},
                )
            session.commit()

    def forget_hits_before(self, cutoff: datetime) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM rate_hit WHERE at < :cutoff"), {"cutoff": store_date(cutoff)})
            session.commit()

    def forget_ips_before(self, cutoff: datetime) -> None:
        """The cost of an old message stays for the spending pages, without the hash of its address."""
        values = {"cutoff": store_date(cutoff)}
        with self._sessions() as session:
            session.execute(text("DELETE FROM rate_hit WHERE at < :cutoff"), values)
            session.execute(text("DELETE FROM ip_seen WHERE last_seen < :cutoff"), values)
            session.execute(text("UPDATE cost_line SET ip_hash = '' WHERE at < :cutoff AND ip_hash <> ''"), values)
            session.commit()

    def ip_hashes(self) -> set[str]:
        with self._sessions() as session:
            return {row[0] for row in session.execute(text("SELECT ip_hash FROM ip_seen"))}

    def visitor_has_messaged(self, visitor_id: str) -> bool:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT visitor_id FROM visitor_seen WHERE visitor_id = :visitor_id"), {"visitor_id": visitor_id}
            ).first()
        return row is not None

    def remember_visitor(self, visitor_id: str, at: datetime) -> None:
        with self._sessions() as session:
            existing = session.execute(
                text("SELECT visitor_id FROM visitor_seen WHERE visitor_id = :visitor_id"), {"visitor_id": visitor_id}
            ).first()
            if existing is None:
                session.execute(
                    text("INSERT INTO visitor_seen (visitor_id, first_seen) VALUES (:visitor_id, :first_seen)"),
                    {"visitor_id": visitor_id, "first_seen": store_date(at)},
                )
                session.commit()


def _total(rows: Iterable[Any]) -> Decimal:
    """Added here, not by the database: the costs are exact decimals kept as text."""
    return sum((Decimal(str(row[0])) for row in rows), Decimal(0))

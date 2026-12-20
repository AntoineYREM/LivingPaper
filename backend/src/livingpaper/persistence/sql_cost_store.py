"""Cost lines, budget limits, rate hits and IP hashes in the database. Never a message text."""

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.domain.costs import CostLine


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
                    "at": _store(line.at),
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
                    at=_read(row[0]),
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

    def spent_on(self, day: str) -> Decimal:
        return sum((line.cost for line in self.lines() if line.day == day and not line.class_id), Decimal(0))

    def spent_by_visitor(self, day: str, visitor_id: str) -> Decimal:
        return sum(
            (line.cost for line in self.lines() if line.day == day and line.visitor_id == visitor_id and not line.class_id),
            Decimal(0),
        )

    def spent_by_ip(self, day: str, ip_hash: str) -> Decimal:
        return sum(
            (line.cost for line in self.lines() if line.day == day and line.ip_hash == ip_hash and not line.class_id),
            Decimal(0),
        )

    def record_message(self, ip_hash: str, at: datetime) -> None:
        with self._sessions() as session:
            session.execute(
                text("INSERT INTO rate_hit (ip_hash, at) VALUES (:ip_hash, :at)"),
                {"ip_hash": ip_hash, "at": _store(at)},
            )
            session.commit()

    def messages_since(self, ip_hash: str, since: datetime) -> int:
        with self._sessions() as session:
            rows = session.execute(text("SELECT at FROM rate_hit WHERE ip_hash = :ip_hash"), {"ip_hash": ip_hash})
            return sum(1 for row in rows if _read(row[0]) >= _aware(since))

    def remember_ip(self, ip_hash: str, at: datetime) -> None:
        with self._sessions() as session:
            existing = session.execute(text("SELECT ip_hash FROM ip_seen WHERE ip_hash = :ip_hash"), {"ip_hash": ip_hash}).first()
            if existing is None:
                session.execute(
                    text("INSERT INTO ip_seen (ip_hash, last_seen) VALUES (:ip_hash, :last_seen)"),
                    {"ip_hash": ip_hash, "last_seen": _store(at)},
                )
            else:
                session.execute(
                    text("UPDATE ip_seen SET last_seen = :last_seen WHERE ip_hash = :ip_hash"),
                    {"ip_hash": ip_hash, "last_seen": _store(at)},
                )
            session.commit()

    def forget_hits_before(self, cutoff: datetime) -> None:
        with self._sessions() as session:
            rows = list(session.execute(text("SELECT id, at FROM rate_hit")))
            for hit_id, at in rows:
                if _read(at) < _aware(cutoff):
                    session.execute(text("DELETE FROM rate_hit WHERE id = :id"), {"id": hit_id})
            session.commit()

    def forget_ips_before(self, cutoff: datetime) -> None:
        with self._sessions() as session:
            rows = list(session.execute(text("SELECT ip_hash, last_seen FROM ip_seen")))
            for ip_hash, last_seen in rows:
                if _read(last_seen) < _aware(cutoff):
                    session.execute(text("DELETE FROM ip_seen WHERE ip_hash = :ip_hash"), {"ip_hash": ip_hash})
                    session.execute(text("DELETE FROM rate_hit WHERE ip_hash = :ip_hash"), {"ip_hash": ip_hash})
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
                    {"visitor_id": visitor_id, "first_seen": _store(at)},
                )
                session.commit()


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _store(value: datetime) -> str:
    return _aware(value).astimezone(UTC).replace(tzinfo=None).isoformat(sep=" ")


def _read(value: datetime | str) -> datetime:
    if isinstance(value, str):
        return _aware(datetime.fromisoformat(value))
    return _aware(value)

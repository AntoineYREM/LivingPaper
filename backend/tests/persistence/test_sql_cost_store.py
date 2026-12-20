"""Cost lines, budget limits, rate hits and IP hashes in the database. No message text is stored."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from livingpaper.domain.costs import CostLine
from livingpaper.persistence.database import database_url, migrate, open_engine, open_sessions
from livingpaper.persistence.sql_cost_store import SqlCostStore


def test_a_cost_line_is_saved_without_any_message(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        store = SqlCostStore(open_sessions(engine))
        store.add_line(
            CostLine(
                at=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
                day="2026-06-01",
                visitor_id="visitor",
                ip_hash="a" * 64,
                kind="reply",
                model_id="m" * 32,
                input_tokens=10,
                cached_input_tokens=0,
                output_tokens=4,
                cost=Decimal("0.001"),
            )
        )
        lines = store.lines()
    finally:
        engine.dispose()

    assert len(lines) == 1
    assert lines[0].cost == Decimal("0.001")
    assert not hasattr(lines[0], "text")
    assert "Hello" not in str(lines[0])


def test_rate_hits_older_than_one_hour_are_deleted_while_the_ip_stays(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    try:
        migrate(engine)
        store = SqlCostStore(open_sessions(engine))
        store.record_message("a" * 64, now - timedelta(hours=2))
        store.record_message("a" * 64, now)
        store.remember_ip("a" * 64, now)
        store.forget_hits_before(now - timedelta(hours=1))
        left = store.messages_since("a" * 64, now - timedelta(days=1))
        hashes = store.ip_hashes()
    finally:
        engine.dispose()

    assert left == 1
    assert hashes == {"a" * 64}

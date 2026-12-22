"""Link tokens in the database: only a hash is stored, consume is atomic, a new token cancels the older one."""

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import inspect, text

from livingpaper.persistence.database import database_url, migrate, open_engine, open_sessions
from livingpaper.persistence.sql_link_tokens import SqlLinkTokens

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _store(tmp_path: Path) -> SqlLinkTokens:
    engine = open_engine(database_url(None, tmp_path))
    migrate(engine)
    return SqlLinkTokens(open_sessions(engine))


def test_the_migration_adds_the_link_token_table(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        assert "email_link_token" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_only_the_hash_of_a_token_is_stored(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.replace("invitation", "ada@example.com", "abc123hash", NOW + timedelta(days=7))

    engine = open_engine(database_url(None, tmp_path))
    try:
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT token_hash, purpose, person FROM email_link_token")).all()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [("abc123hash", "invitation", "ada@example.com")]


def test_consume_is_atomic_so_two_threads_cannot_both_use_the_same_token(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.replace("password_reset", "ada@example.com", "same-hash", NOW + timedelta(hours=1))
    results: list[str] = []

    def take() -> None:
        results.append(store.consume("same-hash", NOW).status)

    threads = [threading.Thread(target=take) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results.count("ok") == 1
    assert results.count("used") == 7


def test_a_new_token_cancels_the_older_one_of_the_same_purpose_and_person(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.replace("invitation", "ada@example.com", "old-hash", NOW + timedelta(days=7))
    store.replace("invitation", "ada@example.com", "new-hash", NOW + timedelta(days=7))

    assert store.inspect("old-hash", NOW).status == "used"
    assert store.inspect("new-hash", NOW).status == "ok"


def test_an_expired_token_is_not_consumed(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.replace("password_reset", "ada@example.com", "late-hash", NOW + timedelta(hours=1))

    seen = store.consume("late-hash", NOW + timedelta(hours=2))

    assert seen.status == "expired"
    assert store.inspect("late-hash", NOW).status == "ok"

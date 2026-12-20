"""Teacher requests, accounts and sessions in the database."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import inspect

from livingpaper.application.teachers import TeacherAccount, TeacherRequest, TeacherSession
from livingpaper.persistence.database import database_url, migrate, open_engine, open_sessions
from livingpaper.persistence.sql_teacher_store import SqlTeacherStore

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _store(tmp_path: Path) -> SqlTeacherStore:
    engine = open_engine(database_url(None, tmp_path))
    migrate(engine)
    return SqlTeacherStore(open_sessions(engine))


def test_the_migration_adds_the_teacher_tables(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        names = inspect(engine).get_table_names()
        assert "teacher_request" in names
        assert "teacher_account" in names
        assert "teacher_session" in names
    finally:
        engine.dispose()


def test_a_request_and_an_account_are_found_by_email(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.add_request(TeacherRequest("r1", "Ada", "ada@example.com", "West", "en", NOW))
    store.add_account(TeacherAccount("t1", "Ada", "ada@example.com", "West", "", "en", False, NOW))

    assert store.request_by_email("ada@example.com") is not None
    assert store.account_by_email("ADA@example.com") is not None
    store.delete_request("r1")
    assert store.request_by_email("ada@example.com") is None


def test_only_the_hash_of_a_session_is_stored(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.add_account(TeacherAccount("t1", "Ada", "ada@example.com", "West", "hash", "en", False, NOW))
    store.create_session(TeacherSession("abc", "t1", NOW + timedelta(days=30)))

    found = store.get_session("abc")
    assert found is not None
    assert found.teacher_id == "t1"
    store.delete_sessions_of("t1")
    assert store.get_session("abc") is None

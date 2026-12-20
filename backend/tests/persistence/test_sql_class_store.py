"""Classes in the database: unique codes, the books of a class, and the ten-class limit under two writers."""

import threading
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import inspect

from livingpaper.application.classes import Classroom
from livingpaper.application.teachers import TeacherAccount
from livingpaper.persistence.database import current_revision, database_url, migrate, open_engine, open_sessions
from livingpaper.persistence.sql_class_store import SqlClassStore
from livingpaper.persistence.sql_teacher_store import SqlTeacherStore


def _teacher(store: SqlTeacherStore, teacher_id: str = "t" * 32) -> str:
    store.add_account(
        TeacherAccount(
            id=teacher_id,
            name="Ada",
            email=f"{teacher_id[:8]}@example.com",
            school="West",
            password_hash="hash",
            language="en",
            disabled=False,
            created_at=datetime(2026, 6, 1, tzinfo=UTC),
        )
    )
    return teacher_id


def _class(teacher_id: str, class_id: str, code: str, name: str = "4e B") -> Classroom:
    return Classroom(
        id=class_id,
        teacher_id=teacher_id,
        name=name,
        code=code,
        book_ids=("alice", "cyrano"),
        closed=False,
        budget=Decimal("2"),
        informed_at=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
        created_at=datetime(2026, 6, 15, 12, 0, tzinfo=UTC),
    )


def test_the_tenth_migration_adds_the_classes(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        revision = current_revision(engine)
        tables = inspect(engine).get_table_names()
        columns = {column["name"] for column in inspect(engine).get_columns("cost_line")}
    finally:
        engine.dispose()

    assert revision == "0011"
    assert "classroom" in tables and "classroom_book" in tables
    assert "class_id" in columns


def test_a_class_is_saved_with_its_books_code_and_informed_date(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        teachers = SqlTeacherStore(open_sessions(engine))
        store = SqlClassStore(open_sessions(engine))
        teacher_id = _teacher(teachers)
        stored = _class(teacher_id, "c" * 32, "K7M4QX")
        assert store.try_add(stored, 10) is True
        found = store.get(stored.id)
        by_code = store.by_code("K7M4QX")
    finally:
        engine.dispose()

    assert found is not None
    assert found.book_ids == ("alice", "cyrano")
    assert found.code == "K7M4QX"
    assert found.informed_at == stored.informed_at
    assert by_code is not None and by_code.id == stored.id


def test_two_writers_cannot_pass_the_class_limit(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        teachers = SqlTeacherStore(open_sessions(engine))
        store = SqlClassStore(open_sessions(engine))
        teacher_id = _teacher(teachers)
        for index in range(9):
            assert store.try_add(_class(teacher_id, f"{index:032d}", f"AAAAA{index}"), 10) is True
        results: list[bool] = []

        def add(suffix: str) -> None:
            results.append(store.try_add(_class(teacher_id, suffix * 32, f"BBBBB{suffix}"), 10))

        workers = [threading.Thread(target=add, args=(letter,)) for letter in ("X", "Y")]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        count = len(store.of_teacher(teacher_id))
    finally:
        engine.dispose()

    assert count == 10
    assert results.count(True) == 1

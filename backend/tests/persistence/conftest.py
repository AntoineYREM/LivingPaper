"""The samples live in tests/samples.py, shared with the tests of the pages. The fixture `engine` is an empty database: SQLite,
and SQL Server too with TEST_DATABASE_URL (a job of the CI)."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine

from livingpaper.persistence.database import database_url, downgrade_all, open_engine
from tests.samples import DEFAULT_PROMPTS, EXAMPLES, NOW, complete_book, new_book

__all__ = ["DEFAULT_PROMPTS", "EXAMPLES", "NOW", "complete_book", "new_book"]


def _databases() -> list[str]:
    names = ["sqlite"]
    if os.environ.get("TEST_DATABASE_URL"):
        names.append("server")
    return names


@pytest.fixture(params=_databases())
def engine(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Engine]:
    """A database without any table: a new SQLite file, or the database of TEST_DATABASE_URL, emptied after the test."""
    setting = os.environ["TEST_DATABASE_URL"] if request.param == "server" else None
    engine = open_engine(database_url(setting, tmp_path))
    downgrade_all(engine)
    try:
        yield engine
    finally:
        downgrade_all(engine)
        engine.dispose()

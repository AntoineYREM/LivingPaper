"""The database of the new data (accounts, conversations, costs): a SQLite file of the data directory by default, SQL Server for
the online site. The tests run on SQLite; with TEST_DATABASE_URL set (the CI job with a SQL Server container), the tests of the
migrations run on that database too."""

import importlib
import io
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect, text

from livingpaper.persistence.database import (
    DEFAULT_FILE_NAME,
    _config,
    current_revision,
    database_url,
    describe,
    downgrade_all,
    head_revision,
    migrate,
    open_engine,
    open_sessions,
)


def test_without_a_setting_the_database_is_a_sqlite_file_of_the_data_directory(tmp_path: Path) -> None:
    url = database_url(None, tmp_path / "data")

    assert url.get_backend_name() == "sqlite"
    assert url.database == str(tmp_path / "data" / DEFAULT_FILE_NAME)


def test_an_empty_setting_is_the_same_as_none(tmp_path: Path) -> None:
    assert database_url("  ", tmp_path) == database_url(None, tmp_path)


def test_the_setting_gives_another_database(tmp_path: Path) -> None:
    url = database_url("mssql+pymssql://livingpaper:secret@db.example:1433/livingpaper", tmp_path)

    assert url.get_backend_name() == "mssql"
    assert url.database == "livingpaper"


def test_a_setting_that_is_not_a_database_address_is_refused_with_the_name_of_the_variable(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="DATABASE_URL") as error:
        database_url("not an address with secret", tmp_path)

    assert "secret" not in str(error.value)


def test_describe_never_shows_the_password(tmp_path: Path) -> None:
    said = describe(database_url("mssql+pymssql://livingpaper:secret@db.example:1433/livingpaper", tmp_path))

    assert "secret" not in said
    assert "db.example" in said
    assert describe(database_url(None, tmp_path)).startswith("SQLite")


def test_the_sqlite_file_and_its_folder_are_created_by_the_migration(tmp_path: Path) -> None:
    data = tmp_path / "data"
    engine = open_engine(database_url(None, data))
    try:
        migrate(engine)
    finally:
        engine.dispose()

    assert (data / DEFAULT_FILE_NAME).is_file()


def test_sqlite_checks_foreign_keys(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        with engine.connect() as connection:
            assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
    finally:
        engine.dispose()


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


def test_a_session_runs_on_the_database(engine: Engine) -> None:
    migrate(engine)

    with open_sessions(engine)() as session:
        assert session.execute(text("SELECT value FROM schema_info WHERE name = 'application'")).scalar_one() == "LivingPaper"


def test_a_new_database_has_no_revision(engine: Engine) -> None:
    assert current_revision(engine) is None


def test_the_migrations_have_one_head() -> None:
    heads = ScriptDirectory.from_config(_config()).get_heads()

    assert len(heads) == 1
    assert heads[0] == "0012"


def test_the_migration_brings_the_database_to_the_last_revision(engine: Engine) -> None:
    migrate(engine)

    assert current_revision(engine) == head_revision()
    assert "schema_info" in inspect(engine).get_table_names()


def test_the_first_migration_writes_which_application_owns_the_database(engine: Engine) -> None:
    migrate(engine)

    with engine.connect() as connection:
        rows = connection.execute(text("SELECT name, value FROM schema_info")).all()
    assert [tuple(row) for row in rows] == [("application", "LivingPaper")]


def test_migrating_again_changes_nothing(engine: Engine) -> None:
    migrate(engine)
    migrate(engine)

    assert current_revision(engine) == head_revision()
    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM schema_info")).scalar_one() == 1


def test_every_migration_can_be_undone(engine: Engine) -> None:
    migrate(engine)

    downgrade_all(engine)

    assert current_revision(engine) is None
    assert "schema_info" not in inspect(engine).get_table_names()


def test_on_sql_server_the_default_of_a_column_is_dropped_before_the_column() -> None:
    # SQL Server refuses to drop a column that a default constraint depends on. Seen without a server, in the SQL it would get.
    migration = importlib.import_module("livingpaper.persistence.migrations.versions.0007_kill_switch")
    script = io.StringIO()
    context = MigrationContext.configure(dialect_name="mssql", opts={"as_sql": True, "output_buffer": script})

    with Operations.context(context):
        migration.downgrade()

    said = script.getvalue().lower()
    assert "sys.default_constraints" in said
    assert said.index("sys.default_constraints") < said.index("drop column blocked")

"""The database of the new data (accounts, conversations, costs; the books stay JSON files): a SQLite file of the data directory
by default, created by itself, or SQL Server for the online site (DATABASE_URL). Its tables are those of the Alembic migrations of
migrations/, run at each start. data/rag.db and data/analysis.db are other SQLite files, left to their own code."""

from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_FILE_NAME = "livingpaper.db"
MIGRATIONS = Path(__file__).resolve().parent / "migrations"
# The databases the application is tested on. Another one may work, but nothing says so.
SUPPORTED = {"sqlite": "SQLite", "mssql": "SQL Server"}
# How long a connection to SQL Server may take before the start fails (seconds), rather than hang.
LOGIN_TIMEOUT = 15


def database_url(setting: str | None, data_directory: Path) -> URL:
    """The address of DATABASE_URL, or else the SQLite file of the data directory. A wrong address is refused by its variable's
    name, never repeated: it may hold a password."""
    if setting is None or not setting.strip():
        return URL.create("sqlite", database=str(data_directory / DEFAULT_FILE_NAME))
    try:
        url = make_url(setting.strip())
    except ArgumentError:
        raise ValueError("DATABASE_URL is not a database address (sqlite:///... or mssql+pymssql://...).") from None
    if url.get_backend_name() not in SUPPORTED:
        raise ValueError(f"DATABASE_URL names a database that is not supported: {url.get_backend_name()} (sqlite or mssql).")
    return url


def describe(url: URL) -> str:
    """Which database is used, for the log: never the password."""
    name = SUPPORTED.get(url.get_backend_name(), url.get_backend_name())
    if url.get_backend_name() == "sqlite":
        return f"SQLite ({url.database})"
    return f"{name} ({url.host}/{url.database})"


def open_engine(url: URL) -> Engine:
    """The engine of the database; nothing connects before it is used. A SQLite file and its folder are made at the first
    connection; SQL Server needs its database created first (docs/how-to-run.md)."""
    if url.get_backend_name() == "sqlite":
        if url.database and url.database != ":memory:":
            Path(url.database).parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url)
        event.listen(engine, "connect", _check_foreign_keys)
        return engine
    # pre_ping: a connection the server closed while the site was quiet is replaced, not used.
    return create_engine(url, pool_pre_ping=True, connect_args={"login_timeout": LOGIN_TIMEOUT})


def open_sessions(engine: Engine) -> sessionmaker[Session]:
    """What the adapters of the next tables (accounts, conversations) open their sessions with."""
    return sessionmaker(engine, expire_on_commit=False)


def migrate(engine: Engine) -> None:
    """Brings the database to the last migration; does nothing on a database already there. One transaction: a migration that
    fails leaves the database as it was (on SQL Server; SQLite cannot undo every change of a table)."""
    with engine.begin() as connection:
        config = _config()
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def downgrade_all(engine: Engine) -> None:
    """Undoes every migration: for the tests, which empty their database before and after."""
    with engine.begin() as connection:
        config = _config()
        config.attributes["connection"] = connection
        command.downgrade(config, "base")


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def head_revision() -> str | None:
    return ScriptDirectory.from_config(_config()).get_current_head()


def _config() -> Config:
    config = Config()
    # The value is read with configparser, where % starts a variable.
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    return config


def _check_foreign_keys(connection: Any, _record: Any) -> None:
    # SQLite checks foreign keys only when asked, on each connection.
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()

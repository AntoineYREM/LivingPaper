"""How Alembic runs the migrations: on the connection that persistence.database gives it (at each start of the application), or,
for `uv run alembic ...` from backend/, on the database of DATABASE_URL and DATA_DIRECTORY."""

import os
from pathlib import Path

from alembic import context
from sqlalchemy import Connection

from livingpaper.persistence.database import database_url, open_engine


def run(connection: Connection) -> None:
    # SQLite cannot change a column in place: "batch" migrations copy the table instead.
    context.configure(connection=connection, render_as_batch=connection.dialect.name == "sqlite")
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("The migrations run on a database: offline SQL scripts are not offered.")

given = context.config.attributes.get("connection")
if given is not None:
    run(given)
else:
    engine = open_engine(database_url(os.environ.get("DATABASE_URL"), Path(os.environ.get("DATA_DIRECTORY", "data"))))
    try:
        with engine.begin() as connection:
            run(connection)
    finally:
        engine.dispose()

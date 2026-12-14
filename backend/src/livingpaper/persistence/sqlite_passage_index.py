"""The passages and their vectors in one SQLite file (data/rag.db), compared with the sqlite-vec extension (SqlitePassageIndex in .NET,
whose files are read and written as they are). The vectors are 32-bit floats in an ordinary table, so any size fits (a virtual table
of sqlite-vec has a fixed size, and the size changes with the model). The file is created at the first save only: someone who does
not use the feature has none. A file that cannot be used (damaged, from a later version, not ours) is reported and never removed or
rewritten. Every value goes through a parameter: each query is a fixed text of this module."""

import json
import math
import sqlite3
import sys
import threading
from array import array
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from livingpaper.application.passages import (
    BookKey,
    FoundPassage,
    PassageIndexProblem,
    PassageIndexState,
    PassageIndexUnusableError,
    PassageScene,
    StoredPassage,
)

FILE_NAME = "rag.db"

# 2 added book.to_check: vectors that came with a file and wait to be checked.
_SCHEMA_VERSION = 2
_SCHEMA = """
    create table book (shelf text not null, id text not null, model text, dimensions integer,
        to_check integer not null default 0, primary key (shelf, id));
    create table passage (shelf text not null, id text not null, number integer not null, text text not null,
        scenes text not null, vector blob, primary key (shelf, id, number));
    pragma user_version = 2;
"""
_FROM_VERSION_1 = """
    alter table book add column to_check integer not null default 0;
    pragma user_version = 2;
"""


class SqlitePassageIndex:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._extension_loads = False
        # One writer at a time in this process; SQLite itself guards against others.
        self._lock = threading.Lock()

    def check(self) -> PassageIndexProblem | None:
        if not self._loads_extension():
            return PassageIndexProblem.EXTENSION_MISSING
        if not self.path.exists():
            return None
        try:
            connection = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True)
            try:
                version = _version(connection)
                # An older file is brought up to date when it is first used.
                usable = 1 <= version <= _SCHEMA_VERSION or (version == 0 and _is_empty(connection))
                return None if usable else PassageIndexProblem.FILE_UNUSABLE
            finally:
                connection.close()
        except (sqlite3.Error, OSError):
            return PassageIndexProblem.FILE_UNUSABLE

    def save_passages(self, book: BookKey, passages: Sequence[StoredPassage]) -> None:
        numbers = [passage.number for passage in passages]
        if any(number < 1 for number in numbers) or len(set(numbers)) != len(numbers):
            raise ValueError("The numbers of the passages must be positive and all different.")
        with self._open(create=bool(passages)) as connection:
            if connection is None:
                return
            with _transaction(connection):
                _remove(connection, book)
                if passages:
                    connection.execute("insert into book (shelf, id) values (:shelf, :id)", _key(book))
                connection.executemany(
                    "insert into passage (shelf, id, number, text, scenes) values (:shelf, :id, :number, :text, :scenes)",
                    (
                        {**_key(book), "number": passage.number, "text": passage.text, "scenes": _scenes_json(passage.scenes)}
                        for passage in passages
                    ),
                )

    def save_vectors(self, book: BookKey, embedding_model: str, vectors: Sequence[Sequence[float]], checked: bool = True) -> None:
        if not embedding_model.strip():
            raise ValueError("The name of the embedding model is missing.")
        if not vectors or not all(_can_be_compared(vector) for vector in vectors) or len({len(v) for v in vectors}) != 1:
            raise ValueError("The vectors must all have the same size, finite numbers and a direction.")
        with self._open(create=False) as connection:
            if connection is None:
                raise ValueError("There must be one vector for each passage of the book.")
            with _transaction(connection):
                numbers = [
                    row[0]
                    for row in connection.execute(
                        "select number from passage where shelf = :shelf and id = :id order by number", _key(book)
                    )
                ]
                if len(numbers) != len(vectors):
                    raise ValueError("There must be one vector for each passage of the book.")
                connection.executemany(
                    "update passage set vector = :vector where shelf = :shelf and id = :id and number = :number",
                    (
                        {**_key(book), "number": number, "vector": _bytes(vector)}
                        for number, vector in zip(numbers, vectors, strict=True)
                    ),
                )
                connection.execute(
                    "update book set model = :model, dimensions = :dimensions, to_check = :to_check where shelf = :shelf and id = :id",
                    {**_key(book), "model": embedding_model, "dimensions": len(vectors[0]), "to_check": 0 if checked else 1},
                )

    def mark_checked(self, book: BookKey) -> None:
        with self._open(create=False) as connection:
            if connection is not None:
                with _transaction(connection):
                    connection.execute("update book set to_check = 0 where shelf = :shelf and id = :id", _key(book))

    def get_vectors(self, book: BookKey) -> list[array]:  # type: ignore[type-arg]
        with self._open(create=False) as connection:
            if connection is None:
                return []
            rows = connection.execute(
                "select vector from passage where shelf = :shelf and id = :id and vector is not null order by number", _key(book)
            )
            return [_floats(row[0]) for row in rows]

    def get_state(self, book: BookKey) -> PassageIndexState | None:
        with self._open(create=False) as connection:
            return None if connection is None else _state(connection, book)

    def get_passages(self, book: BookKey) -> list[StoredPassage]:
        with self._open(create=False) as connection:
            if connection is None:
                return []
            rows = connection.execute(
                "select number, text, scenes from passage where shelf = :shelf and id = :id order by number", _key(book)
            )
            return [_passage(row) for row in rows]

    def search(self, book: BookKey, query: Sequence[float], count: int) -> list[FoundPassage]:
        if count < 1:
            raise ValueError("At least one passage is searched.")
        if not _can_be_compared(query):
            raise PassageIndexUnusableError("The vector of the search cannot be compared with others.")
        with self._open(create=False) as connection:
            if connection is None:
                return []
            state = _state(connection, book)
            if state is None or state.embedding_model is None:
                return []
            if state.vector_size != len(query):
                raise PassageIndexUnusableError("The vector of the search does not have the size of those of the book.")
            rows = connection.execute(
                "select number, text, scenes, vec_distance_cosine(vector, :query) as distance from passage "
                "where shelf = :shelf and id = :id and vector is not null order by distance, number limit :count",
                {**_key(book), "query": _bytes(query), "count": count},
            )
            return [FoundPassage(_passage(row), float(row[3])) for row in rows]

    def delete(self, book: BookKey) -> None:
        with self._open(create=False) as connection:
            if connection is not None:
                with _transaction(connection):
                    _remove(connection, book)

    # ---- The file ----

    @contextmanager
    def _open(self, create: bool) -> Iterator[sqlite3.Connection | None]:
        """A connection with the extension loaded and the tables there; None when there is no file and none is wanted. Closed after
        use: an open file could not be moved or replaced."""
        if not self._loads_extension():
            raise PassageIndexUnusableError("SQLite or its vector extension cannot be loaded.")
        with self._lock:
            try:
                if not self.path.exists():
                    if not create:
                        yield None
                        return
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                connection = _connect(self.path, "rwc" if create else "rw")
                try:
                    _load_extension(connection)
                    _bring_up_to_date(connection)
                    yield connection
                finally:
                    connection.close()
            except (sqlite3.Error, OSError, json.JSONDecodeError, TypeError) as error:
                # The message of SQLite names tables and columns, never the values written.
                raise PassageIndexUnusableError("The index of the passages cannot be used.") from error

    def _loads_extension(self) -> bool:
        """A success is remembered; a failure is checked again next time."""
        if self._extension_loads:
            return True
        try:
            connection = sqlite3.connect(":memory:")
            try:
                _load_extension(connection)
            finally:
                connection.close()
        except (sqlite3.Error, AttributeError, ImportError, OSError):
            return False
        self._extension_loads = True
        return True


def _connect(path: Path, mode: str) -> sqlite3.Connection:
    # Autocommit: the transactions are opened by hand (_transaction), so a read never holds a lock.
    return sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, isolation_level=None, timeout=30, check_same_thread=False)


def _load_extension(connection: sqlite3.Connection) -> None:
    import sqlite_vec

    connection.enable_load_extension(True)
    try:
        sqlite_vec.load(connection)
    finally:
        connection.enable_load_extension(False)


def _bring_up_to_date(connection: sqlite3.Connection) -> None:
    version = _version(connection)
    if version == 0:
        # A new file. Checked again under the lock of the transaction: another call may have just made the tables.
        with _transaction(connection):
            if _version(connection) == 0 and _is_empty(connection):
                _run_script(connection, _SCHEMA)
        version = _version(connection)
    if version == 1:
        with _transaction(connection):
            if _version(connection) == 1:
                _run_script(connection, _FROM_VERSION_1)
        version = _version(connection)
    if version != _SCHEMA_VERSION:
        raise PassageIndexUnusableError("The file of the index is not one this version can use.")


def _run_script(connection: sqlite3.Connection, script: str) -> None:
    """Statement by statement, inside the transaction already open (executescript would commit it)."""
    for statement in script.split(";"):
        if statement.strip():
            connection.execute(statement)


@contextmanager
def _transaction(connection: sqlite3.Connection) -> Iterator[None]:
    connection.execute("begin immediate")
    try:
        yield
    except BaseException:
        connection.execute("rollback")
        raise
    connection.execute("commit")


def _version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("pragma user_version").fetchone()[0])


def _is_empty(connection: sqlite3.Connection) -> bool:
    return int(connection.execute("select count(*) from sqlite_master").fetchone()[0]) == 0


def _key(book: BookKey) -> dict[str, Any]:
    return {"shelf": str(book.shelf), "id": book.id}


def _remove(connection: sqlite3.Connection, book: BookKey) -> None:
    connection.execute("delete from passage where shelf = :shelf and id = :id", _key(book))
    connection.execute("delete from book where shelf = :shelf and id = :id", _key(book))


def _state(connection: sqlite3.Connection, book: BookKey) -> PassageIndexState | None:
    row = connection.execute(
        "select (select count(*) from passage where shelf = :shelf and id = :id), model, dimensions, to_check "
        "from book where shelf = :shelf and id = :id",
        _key(book),
    ).fetchone()
    if row is None:
        return None
    count, model, dimensions, to_check = row
    return PassageIndexState(int(count), model, int(dimensions or 0), unchecked=model is not None and int(to_check) != 0)


def _passage(row: Sequence[Any]) -> StoredPassage:
    return StoredPassage(int(row[0]), str(row[1]), _scenes_from_json(str(row[2])))


def _scenes_json(scenes: Sequence[PassageScene]) -> str:
    """As .NET writes them (camelCase, letters not escaped beyond what JSON needs)."""
    return json.dumps(
        [{"summary": scene.summary, "present": list(scene.present)} for scene in scenes],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _scenes_from_json(text: str) -> tuple[PassageScene, ...]:
    items = json.loads(text) or []
    if not isinstance(items, list):
        raise TypeError("The scenes of a passage are not a list.")
    return tuple(
        PassageScene(str(item.get("summary") or ""), tuple(str(name) for name in item.get("present") or ()))
        for item in items
        if isinstance(item, dict)
    )


def _can_be_compared(vector: Sequence[float]) -> bool:
    """A vector of zeros has no direction: its distance to another is not a number."""
    return len(vector) > 0 and all(math.isfinite(number) for number in vector) and any(number != 0 for number in vector)


def _bytes(vector: Sequence[float]) -> bytes:
    """The format sqlite-vec reads: the floats one after the other, little-endian."""
    floats = array("f", vector)
    if floats.itemsize != 4:
        raise PassageIndexUnusableError("This platform has no 32-bit floats.")
    return _little_endian(floats).tobytes()


def _floats(data: bytes) -> array:  # type: ignore[type-arg]
    floats = array("f")
    floats.frombytes(data)
    return _little_endian(floats)


def _little_endian(floats: array) -> array:  # type: ignore[type-arg]
    if sys.byteorder == "big":
        floats.byteswap()
    return floats

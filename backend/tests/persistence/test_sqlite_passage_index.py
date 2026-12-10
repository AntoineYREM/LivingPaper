"""The passages and their vectors in data/rag.db, in the format of the .NET version (SqlitePassageIndex)."""

import sqlite3
from pathlib import Path

import pytest

from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    PassageIndexProblem,
    PassageIndexState,
    PassageIndexUnusableError,
    PassageScene,
    StoredPassage,
)
from livingpaper.persistence.sqlite_passage_index import SqlitePassageIndex

BOOK = BookKey(BookShelf.LIBRARY, "madame-bovary")
OTHER = BookKey(BookShelf.EXAMPLES, "madame-bovary")
SCENE = PassageScene("Emma meets Charles at the farm — « bonjour ».", ("Emma", "Charles"))
PASSAGES = [
    StoredPassage(1, "Emma opened the window.", (SCENE,)),
    StoredPassage(2, "The town was asleep.", ()),
    StoredPassage(3, "Rodolphe came.", ()),
]
VECTORS = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.6, 0.8, 0.0]]

# The tables as the .NET version made them before to_check (schema 1).
DOTNET_VERSION_1 = """
    create table book (shelf text not null, id text not null, model text, dimensions integer, primary key (shelf, id));
    create table passage (shelf text not null, id text not null, number integer not null, text text not null,
        scenes text not null, vector blob, primary key (shelf, id, number));
    pragma user_version = 1;
"""


def index(tmp_path: Path) -> SqlitePassageIndex:
    return SqlitePassageIndex(tmp_path / "data" / "rag.db")


def test_no_file_is_made_before_passages_are_kept(tmp_path: Path) -> None:
    passages = index(tmp_path)

    assert passages.check() is None
    assert passages.get_state(BOOK) is None and passages.get_passages(BOOK) == [] and passages.search(BOOK, [1.0], 3) == []
    passages.delete(BOOK)
    passages.save_passages(BOOK, [])
    assert not passages.path.exists()


def test_passages_are_kept_with_their_scenes_then_their_vectors(tmp_path: Path) -> None:
    passages = index(tmp_path)

    passages.save_passages(BOOK, PASSAGES)
    assert passages.get_state(BOOK) == PassageIndexState(3, None, 0)
    assert passages.get_vectors(BOOK) == []
    passages.save_vectors(BOOK, "bge-m3", VECTORS)

    assert passages.get_passages(BOOK) == PASSAGES
    assert passages.get_state(BOOK) == PassageIndexState(3, "bge-m3", 3)
    assert [list(vector) for vector in passages.get_vectors(BOOK)] == [pytest.approx(v) for v in VECTORS]
    assert passages.get_state(OTHER) is None


def test_the_nearest_passages_come_first(tmp_path: Path) -> None:
    passages = index(tmp_path)
    passages.save_passages(BOOK, PASSAGES)
    passages.save_vectors(BOOK, "bge-m3", VECTORS)

    found = passages.search(BOOK, [0.0, 1.0, 0.0], 2)

    assert [item.passage.number for item in found] == [2, 3]
    assert found[0].distance == pytest.approx(0.0, abs=1e-6) and found[1].distance == pytest.approx(0.2, abs=1e-6)
    with pytest.raises(PassageIndexUnusableError):
        passages.search(BOOK, [1.0, 0.0], 2)
    with pytest.raises(PassageIndexUnusableError):
        passages.search(BOOK, [0.0, 0.0, 0.0], 2)


def test_vectors_that_came_with_a_file_wait_to_be_checked(tmp_path: Path) -> None:
    passages = index(tmp_path)
    passages.save_passages(BOOK, PASSAGES)
    passages.save_vectors(BOOK, "bge-m3", VECTORS, checked=False)

    assert passages.get_state(BOOK) == PassageIndexState(3, "bge-m3", 3, unchecked=True)
    passages.mark_checked(BOOK)
    assert passages.get_state(BOOK) == PassageIndexState(3, "bge-m3", 3)


@pytest.mark.parametrize(
    "vectors", [[[1.0, 0.0]] * 2, [[1.0, 0.0], [0.0, 1.0], [1.0]], [[1.0], [0.0], [1.0]], [[1.0], [float("nan")], [1.0]], []]
)
def test_vectors_that_cannot_be_used_are_refused_and_change_nothing(tmp_path: Path, vectors: list[list[float]]) -> None:
    passages = index(tmp_path)
    passages.save_passages(BOOK, PASSAGES)

    with pytest.raises(ValueError, match="vector"):
        passages.save_vectors(BOOK, "bge-m3", vectors)

    assert passages.get_state(BOOK) == PassageIndexState(3, None, 0)


def test_passages_kept_again_replace_those_of_the_book_and_their_vectors(tmp_path: Path) -> None:
    passages = index(tmp_path)
    passages.save_passages(BOOK, PASSAGES)
    passages.save_vectors(BOOK, "bge-m3", VECTORS)
    passages.save_passages(OTHER, PASSAGES[:1])

    passages.save_passages(BOOK, PASSAGES[1:])

    assert passages.get_state(BOOK) == PassageIndexState(2, None, 0)
    passages.delete(BOOK)
    assert passages.get_state(BOOK) is None and passages.get_passages(OTHER) == PASSAGES[:1]


@pytest.mark.parametrize("numbers", [[1, 1], [0, 1]])
def test_passages_numbered_wrongly_are_refused(tmp_path: Path, numbers: list[int]) -> None:
    with pytest.raises(ValueError, match="numbers"):
        index(tmp_path).save_passages(BOOK, [StoredPassage(number, "text", ()) for number in numbers])


def test_a_file_written_by_dotnet_is_read_as_it_is(tmp_path: Path) -> None:
    path = tmp_path / "rag.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(DOTNET_VERSION_1)
        connection.execute("insert into book values ('library', 'madame-bovary', 'bge-m3:latest', 2)")
        connection.execute(
            "insert into passage values ('library', 'madame-bovary', 1, 'Emma.', ?, ?)",
            ('[{"summary":"Emma meets Charles.","present":["Emma","Charles"]}]', bytes.fromhex("0000803f00000000")),
        )
    connection.close()
    passages = SqlitePassageIndex(path)

    assert passages.check() is None
    assert passages.get_state(BOOK) == PassageIndexState(1, "bge-m3:latest", 2)
    assert passages.get_passages(BOOK) == [StoredPassage(1, "Emma.", (PassageScene("Emma meets Charles.", ("Emma", "Charles")),))]
    assert [list(vector) for vector in passages.get_vectors(BOOK)] == [[1.0, 0.0]]
    with sqlite3.connect(path) as connection:
        assert connection.execute("pragma user_version").fetchone()[0] == 2
    connection.close()


def test_scenes_are_written_as_dotnet_writes_them(tmp_path: Path) -> None:
    passages = index(tmp_path)
    passages.save_passages(BOOK, PASSAGES[:1])

    with sqlite3.connect(passages.path) as connection:
        scenes = connection.execute("select scenes from passage").fetchone()[0]
    connection.close()

    assert scenes == '[{"summary":"Emma meets Charles at the farm — « bonjour ».","present":["Emma","Charles"]}]'


@pytest.mark.parametrize("content", [b"not a database at all, only some text" * 50, None])
def test_a_file_that_cannot_be_used_is_reported_and_never_changed(tmp_path: Path, content: bytes | None) -> None:
    path = tmp_path / "rag.db"
    if content is None:
        with sqlite3.connect(path) as connection:
            connection.execute("pragma user_version = 9")
            connection.execute("create table other (x)")
        connection.close()
    else:
        path.write_bytes(content)
    before = path.read_bytes()
    passages = SqlitePassageIndex(path)

    assert passages.check() == PassageIndexProblem.FILE_UNUSABLE
    with pytest.raises(PassageIndexUnusableError):
        passages.save_passages(BOOK, PASSAGES)
    assert path.read_bytes() == before


def test_an_extension_that_cannot_be_loaded_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(connection: sqlite3.Connection) -> None:
        raise sqlite3.OperationalError("not authorized")

    monkeypatch.setattr("sqlite_vec.load", refuse)
    passages = index(tmp_path)

    assert passages.check() == PassageIndexProblem.EXTENSION_MISSING
    with pytest.raises(PassageIndexUnusableError):
        passages.get_state(BOOK)

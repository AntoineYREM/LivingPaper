import json
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from livingpaper.application.books import BookUnreadableError
from livingpaper.domain.book import BookId
from livingpaper.persistence.json_book_repository import MAX_FILE_BYTES, JsonBookRepository
from tests.persistence.conftest import NOW, complete_book, new_book


@pytest.fixture
def books(tmp_path: Path) -> Path:
    return tmp_path / "books"


@pytest.fixture
def repository(books: Path) -> JsonBookRepository:
    return JsonBookRepository(books)


def file_of(books: Path, book_id: BookId) -> Path:
    return books / f"{book_id}.json"


def test_save_then_get_returns_the_same_book(repository: JsonBookRepository) -> None:
    book = complete_book()

    repository.save(book)

    assert repository.get(book.id) == book


def test_save_writes_one_readable_file_with_a_schema_version(repository: JsonBookRepository, books: Path) -> None:
    book = complete_book()

    repository.save(book)

    text = file_of(books, book.id).read_text(encoding="utf-8")
    document = json.loads(text)
    assert (document["schemaVersion"], document["id"], document["status"]) == (4, str(book.id), "Done")
    assert "\n" in text


def test_save_writes_accents_as_they_are(repository: JsonBookRepository, books: Path) -> None:
    book = new_book(title="Les Misérables")

    repository.save(book)

    assert "Les Misérables" in file_of(books, book.id).read_text(encoding="utf-8")


def test_save_replaces_the_existing_file(repository: JsonBookRepository) -> None:
    book = complete_book()
    repository.save(book)
    book.title = "Le Malade imaginaire (2)"

    repository.save(book)

    saved = repository.get(book.id)
    assert saved is not None
    assert saved.title == "Le Malade imaginaire (2)"


def test_save_leaves_no_temporary_file_behind(repository: JsonBookRepository, books: Path) -> None:
    book = complete_book()

    repository.save(book)
    repository.save(book)

    assert [path.name for path in books.iterdir()] == [f"{book.id}.json"]


def test_save_when_the_file_cannot_be_replaced_raises_and_removes_its_temporary_file(
    repository: JsonBookRepository, books: Path
) -> None:
    book = new_book()
    file_of(books, book.id).mkdir(parents=True)  # a folder where the file should go: the final rename must fail

    with pytest.raises(OSError):
        repository.save(book)

    assert list(books.iterdir()) == [file_of(books, book.id)]


def test_save_refuses_a_text_longer_than_allowed_and_keeps_the_existing_file(repository: JsonBookRepository, books: Path) -> None:
    book = complete_book()
    repository.save(book)
    before = file_of(books, book.id).read_bytes()
    book.title = "t" * 301

    with pytest.raises(ValueError, match="title"):
        repository.save(book)

    assert file_of(books, book.id).read_bytes() == before


def test_get_returns_none_when_there_is_no_such_book(repository: JsonBookRepository) -> None:
    assert repository.get(BookId.new()) is None


@pytest.mark.parametrize("content", ["{ this is not json", "", "[]", '{"schemaVersion": 999, "id": "ID"}'])
def test_get_raises_book_unreadable_when_the_file_is_corrupt(repository: JsonBookRepository, books: Path, content: str) -> None:
    book_id = BookId.new()
    books.mkdir()
    file_of(books, book_id).write_text(content, encoding="utf-8")

    with pytest.raises(BookUnreadableError) as error:
        repository.get(book_id)

    assert error.value.storage_name == f"{book_id}.json"


def test_get_raises_book_unreadable_when_the_file_is_much_bigger_than_any_book(
    repository: JsonBookRepository, books: Path
) -> None:
    book_id = BookId.new()
    books.mkdir()
    file_of(books, book_id).write_bytes(b" " * (MAX_FILE_BYTES + 1))

    with pytest.raises(BookUnreadableError, match="too large"):
        repository.get(book_id)


def test_list_returns_an_empty_list_when_the_folder_does_not_exist_yet(repository: JsonBookRepository) -> None:
    listing = repository.list()

    assert (listing.books, listing.unreadable) == ([], [])


def test_list_returns_the_most_recently_sent_book_first(repository: JsonBookRepository) -> None:
    older, newer = new_book(NOW - timedelta(days=1)), new_book(NOW)
    repository.save(older)
    repository.save(newer)

    assert [book.id for book in repository.list().books] == [newer.id, older.id]


def test_list_reports_unreadable_files_without_hiding_the_other_books(repository: JsonBookRepository, books: Path) -> None:
    book = complete_book()
    repository.save(book)
    broken = BookId.new()
    file_of(books, broken).write_text("{", encoding="utf-8")

    listing = repository.list()

    assert [item.id for item in listing.books] == [book.id]
    assert [item.storage_name for item in listing.unreadable] == [f"{broken}.json"]


def test_list_ignores_step_files_temporary_files_and_files_that_are_not_books(
    repository: JsonBookRepository, books: Path
) -> None:
    book = complete_book()
    repository.save(book)
    (books / f"{book.id}.steps.json").write_text("{}", encoding="utf-8")
    (books / f"{book.id}.json.abc.tmp").write_text("{", encoding="utf-8")
    (books / "notes.txt").write_text("hello", encoding="utf-8")
    (books / "Readme.json").write_text("{}", encoding="utf-8")

    listing = repository.list()

    assert [item.id for item in listing.books] == [book.id]
    assert listing.unreadable == []


def test_list_reports_a_file_whose_name_could_be_an_address_but_which_is_not_a_book(
    repository: JsonBookRepository, books: Path
) -> None:
    books.mkdir()
    (books / "notes.json").write_text("{}", encoding="utf-8")

    assert [item.storage_name for item in repository.list().unreadable] == ["notes.json"]


def test_delete_removes_the_book_and_its_steps_and_returns_true(repository: JsonBookRepository, books: Path) -> None:
    book = complete_book()
    repository.save(book)
    steps = books / f"{book.id}.steps.json"
    steps.write_text("{}", encoding="utf-8")

    assert repository.delete(book.id)
    assert not file_of(books, book.id).exists()
    assert not steps.exists()


def test_delete_returns_false_when_there_is_no_such_book(repository: JsonBookRepository) -> None:
    assert not repository.delete(BookId.new())


def test_a_book_written_while_it_is_read_is_always_read_whole(repository: JsonBookRepository) -> None:
    # The analysis writes the book at each step while the page reads it to show the progress.
    book = complete_book()
    repository.save(book)
    failures: list[BaseException] = []

    def write() -> None:
        for number in range(100):
            book.parts_done = number
            repository.save(book)

    def read() -> None:
        try:
            for _ in range(100):
                assert repository.get(book.id) is not None
        except BaseException as error:
            failures.append(error)

    threads = [threading.Thread(target=write), threading.Thread(target=read), threading.Thread(target=read)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert failures == []

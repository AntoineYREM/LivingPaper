import json
import shutil
import threading
from pathlib import Path
from unittest.mock import patch

import pytest

from livingpaper.domain.book import BookId, BookStatus
from livingpaper.persistence import json_example_catalog
from livingpaper.persistence.book_file import book_to_document
from livingpaper.persistence.json_example_catalog import JsonExampleCatalog
from tests.samples import EXAMPLES, complete_book


def write(folder: Path, name: str, document: object) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(document), encoding="utf-8")


def example(title: str = "Le Malade imaginaire", book_id: str = "le-malade-imaginaire") -> dict[str, object]:
    book = complete_book()
    book.id = BookId.parse(book_id)
    book.title = title
    return book_to_document(book)


def test_an_example_is_read_whatever_its_file_is_named_and_listed_by_title(tmp_path: Path) -> None:
    write(tmp_path, "z.json", example("le Tartuffe", "le-tartuffe"))
    write(tmp_path, "a.json", example("Phèdre", "phedre"))
    write(tmp_path, "m.json", example("Andromaque", "andromaque"))

    listing = JsonExampleCatalog(tmp_path).list()

    assert [book.title for book in listing.books] == ["Andromaque", "le Tartuffe", "Phèdre"]
    assert listing.unreadable == []


def test_get_finds_an_example_and_an_unknown_id_is_none(tmp_path: Path) -> None:
    write(tmp_path, "malade.json", example())
    catalog = JsonExampleCatalog(tmp_path)

    found = catalog.get(BookId.parse("le-malade-imaginaire"))

    assert found is not None and found.title == "Le Malade imaginaire"
    assert catalog.get(BookId.parse("other")) is None


@pytest.mark.parametrize("make", [lambda p: p / "missing", lambda p: p])
def test_a_missing_or_empty_directory_gives_no_example(tmp_path: Path, make: object) -> None:
    listing = JsonExampleCatalog(make(tmp_path)).list()  # type: ignore[operator]

    assert listing.books == [] and listing.unreadable == []


def test_an_invalid_example_is_left_out_with_its_reason_and_the_others_are_kept(tmp_path: Path) -> None:
    write(tmp_path, "good.json", example())
    (tmp_path / "broken.json").write_text("{ not json", encoding="utf-8")
    write(tmp_path, "no-id.json", {**example(), "id": "Not An Id"})
    write(tmp_path, "running.json", {**example("Running", "running"), "status": "Running"})
    write(tmp_path, "nobody.json", {**example("Nobody", "nobody"), "characters": []})
    write(tmp_path, "twin.json", example("Twin"))
    write(tmp_path, "long.json", {**example("Long", "long"), "title": "x" * 1000})

    listing = JsonExampleCatalog(tmp_path).list()

    assert [book.title for book in listing.books] == ["Le Malade imaginaire"]
    reasons = {item.storage_name: item.reason for item in listing.unreadable}
    assert reasons["broken.json"] == "the file is not valid JSON for a book"
    assert reasons["no-id.json"] == "the id in the file is not valid"
    assert reasons["running.json"] == reasons["nobody.json"]
    assert reasons["running.json"].startswith("an example must be an analyzed book")
    assert reasons["twin.json"] == "another example has the same id"
    assert reasons["long.json"].startswith("text longer than allowed")


def test_a_file_too_large_is_left_out_without_being_read(tmp_path: Path) -> None:
    write(tmp_path, "big.json", example())
    with patch.object(json_example_catalog, "MAX_IMPORT_BYTES", 10), patch.object(json_example_catalog, "read_bytes") as read:
        listing = JsonExampleCatalog(tmp_path).list()

    assert listing.unreadable[0].reason == "the file is too large"
    read.assert_not_called()


def test_other_files_and_folders_are_ignored(tmp_path: Path) -> None:
    write(tmp_path, "malade.json", example())
    write(tmp_path, "malade.steps.json", {"steps": []})
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    write(tmp_path / "archive", "old.json", example("Old", "old"))

    listing = JsonExampleCatalog(tmp_path).list()

    assert [book.title for book in listing.books] == ["Le Malade imaginaire"]
    assert listing.unreadable == []


def test_the_directory_is_read_once_even_when_many_ask_at_once(tmp_path: Path) -> None:
    write(tmp_path, "malade.json", example())
    catalog = JsonExampleCatalog(tmp_path)
    with patch.object(json_example_catalog, "_load", wraps=json_example_catalog._load) as load:
        threads = [threading.Thread(target=catalog.list) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        (tmp_path / "malade.json").unlink()
        catalog.list()

    assert load.call_count == 1


def test_the_shipped_examples_are_valid_analyzed_books_with_their_passages(tmp_path: Path) -> None:
    for path in EXAMPLES.glob("*.json"):
        shutil.copy(path, tmp_path / path.name)
    catalog = JsonExampleCatalog(tmp_path)

    listing = catalog.list()

    assert listing.unreadable == []
    assert len(listing.books) >= 3
    for book in listing.books:
        assert book.status == BookStatus.DONE and book.characters and book.plot_summary
        assert catalog.count_passages(book.id) > 0
        passages = catalog.get_passages(book.id)
        assert passages is not None and passages.embedding_model == "bge-m3"

from pathlib import Path

from livingpaper.domain.book import BookId
from livingpaper.persistence.file_book_text_store import FileBookTextStore


def test_the_text_of_a_book_is_kept_in_utf8_until_it_is_deleted(tmp_path: Path) -> None:
    store = FileBookTextStore(tmp_path / "uploads")
    book_id = BookId("le-phare")

    assert store.read(book_id) is None
    store.save(book_id, "Élise\fpage two")

    assert (tmp_path / "uploads" / "le-phare.txt").read_bytes() == "Élise\fpage two".encode()
    assert store.read(book_id) == "Élise\fpage two"
    store.delete(book_id)
    store.delete(book_id)
    assert store.read(book_id) is None

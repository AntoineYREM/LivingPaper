"""0.3.0: the address of a book is the slug of its title (/books/cyrano-de-bergerac), no longer 32 random characters. At start, a
book of the library that still has an old identifier is renamed: its file, the steps of its analysis ({id}.steps.json), its waiting
text (uploads/{id}.txt), and the id written in the file. It is safe to run again: a book already done is skipped. Nothing is deleted
but the old file, after the new one is written."""

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from livingpaper.domain.book import BookId
from livingpaper.persistence.atomic_file import delete_if_exists, read_bytes, write_atomically
from livingpaper.persistence.book_file import CURRENT_SCHEMA_VERSION
from livingpaper.persistence.json_book_repository import EXTENSION, MAX_FILE_BYTES, STEPS_SUFFIX


def migrate_book_addresses(books: Path, uploads: Path, reserved_ids: Iterable[str]) -> list[tuple[str, str]]:
    """The identifiers that changed, old then new. reserved_ids are the addresses of the examples: a book must not take one."""
    if not books.is_dir():
        return []
    names = [path.name.removesuffix(EXTENSION) for path in books.glob(f"*{EXTENSION}") if not path.name.endswith(STEPS_SUFFIX)]
    taken = set(names) | set(reserved_ids)

    old: list[tuple[datetime, str, str, dict[str, Any]]] = []
    for name in names:
        book_id = BookId.try_parse(name)
        if book_id is None or not book_id.is_old_identifier:
            continue
        read = _try_read(books / f"{name}{EXTENSION}", name)
        if read is not None:
            title, sent_at, document = read
            old.append((sent_at, name, title, document))

    moved: list[tuple[str, str]] = []
    # The oldest book gets the plain address when two titles give the same slug.
    for _, name, title, document in sorted(old, key=lambda book: (book[0], book[1])):
        slug = str(BookId.from_title(title, taken.__contains__))
        taken.add(slug)
        _move(books / f"{name}{STEPS_SUFFIX}", books / f"{slug}{STEPS_SUFFIX}")
        _move(uploads / f"{name}.txt", uploads / f"{slug}.txt")
        document["id"] = slug
        if isinstance(document.get("schemaVersion"), int) and document["schemaVersion"] < CURRENT_SCHEMA_VERSION:
            document["schemaVersion"] = CURRENT_SCHEMA_VERSION
        write_atomically(books / f"{slug}{EXTENSION}", json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8"))
        delete_if_exists(books / f"{name}{EXTENSION}")
        moved.append((name, slug))
    return moved


def _try_read(path: Path, name: str) -> tuple[str, datetime, dict[str, Any]] | None:
    """A file that is not a book (damaged, too big) is left alone: the library lists it as unreadable, as before."""
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        document = json.loads(read_bytes(path))
    except (OSError, ValueError):
        return None
    if not isinstance(document, dict) or not isinstance(document.get("title"), str) or document.get("id") != name:
        return None
    try:
        sent_at = datetime.fromisoformat(document["sentAt"])
        sent_at = sent_at if sent_at.tzinfo else sent_at.replace(tzinfo=UTC)
    except (KeyError, TypeError, ValueError):
        sent_at = datetime.min.replace(tzinfo=UTC)
    return document["title"], sent_at, document


def _move(source: Path, target: Path) -> None:
    if source.is_file() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        source.rename(target)

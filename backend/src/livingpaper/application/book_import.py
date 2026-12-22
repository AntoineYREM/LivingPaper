"""The rules of an imported book that the file format does not check, the copy that is kept, and the name of an exported file
(private parts of BookService in .NET)."""

import unicodedata
from dataclasses import replace
from datetime import datetime

from livingpaper.domain.book import Book, BookId, BookStatus, Character
from livingpaper.domain.character_validation import CharacterDraft, validate_character


def check_imported(book: Book) -> tuple[bool, str | None] | None:
    """None when the book can be kept. Else (analyzed, detail): analyzed False when it is not an analyzed book, else the field at
    fault, never what is written in it."""
    if book.status != BookStatus.DONE or not book.characters:
        return False, None
    if not normalize(book.title) or has_control(book.title):
        return True, "title"
    for name, text in (("fileName", book.file_name), ("providerName", book.provider_name), ("model", book.model)):
        if has_control(text or ""):
            return True, name
    for name, text in (("summary", book.summary), ("storySummary", book.story_summary), ("plotSummary", book.plot_summary)):
        if any(is_control(character) and character not in "\n\r\t" for character in text or ""):
            return True, name
    for language, texts in book.translations.items():
        for text in (texts.summary or "", *texts.descriptions.values()):
            if any(is_control(character) and character not in "\n\r\t" for character in text):
                return True, f"translations.{language}"
    if len({character.position for character in book.characters}) != len(book.characters):
        return True, "characters: two have the same position"
    for index, character in enumerate(book.characters):
        others = [other.name for position, other in enumerate(book.characters) if position != index]
        errors = validate_character(CharacterDraft(character.name, character.short_description, character.chat_profile), others)
        if errors:
            return True, f"characters[{index}].{errors[0].field}: {errors[0].code}"
    return None


def cleaned_copy(source: Book, book_id: BookId, file_name: str) -> Book:
    """The book as it is kept: done, the texts cleaned like those of a sheet that is saved, nothing of an analysis that ran."""
    characters = []
    for character in source.characters:
        cleaned = CharacterDraft(character.name, character.short_description, character.chat_profile).normalized()
        characters.append(
            Character(character.position, cleaned.name or "", cleaned.short_description or "", cleaned.chat_profile or "")
        )
    return replace(
        source,
        id=book_id,
        title=source.title.strip(),
        file_name=file_name,
        status=BookStatus.DONE,
        story_try=0,
        story_tries=0,
        story_written=False,
        error_code=None,
        error_detail=None,
        index_done=0,
        index_total=0,
        index_error_code=None,
        characters=characters,
    )


def copy_of_example(example: Book, book_id: BookId, now: datetime) -> Book:
    """An example as a book of the library: done, with its sheets, which can then be edited."""
    return replace(
        cleaned_copy(example, book_id, example.file_name),
        title=example.title,
        sent_at=now,
        updated_at=now,
        characters=list(example.characters),
    )


def export_file_name(title: str) -> str:
    """A plain ASCII name for the downloaded file: letters and digits of the title, accents removed, anything else a hyphen. Never a
    path, a quote or a line break, whatever the title holds."""
    slug: list[str] = []
    for character in unicodedata.normalize("NFD", title):
        if unicodedata.category(character) == "Mn":
            continue
        lower = character.lower() if len(character.lower()) == 1 else character
        if "a" <= lower <= "z" or "0" <= lower <= "9":
            slug.append(lower)
        elif slug and slug[-1] != "-":
            slug.append("-")
    name = "".join(slug).strip("-")
    name = name[:60].strip("-") if len(name) > 60 else name
    return (name or "book") + ".json"


def normalize(text: str | None) -> str:
    """Control characters become spaces and runs of spaces become one; a line break in a title would break a page."""
    return " ".join("".join(" " if is_control(character) else character for character in text or "").split())


def is_control(character: str) -> bool:
    return ord(character) < 0x20 or 0x7F <= ord(character) <= 0x9F


def has_control(text: str) -> bool:
    return any(is_control(character) for character in text)

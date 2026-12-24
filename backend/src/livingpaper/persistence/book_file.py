"""The shape of data/books/{id}.json, of an exported book and of an example: the same format as the .NET version, so files go both
ways. Kept apart from the domain, so the file can evolve (schemaVersion) without changing the business model.

Everything read from a file is untrusted. It is checked in two steps, as .NET does: the types first (a number where a number goes;
anything else is "not valid JSON for a book"), then the meaning (the id, the status, the limits), with a reason for each refusal."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from livingpaper.domain.book import SOURCE_LANGUAGE, Book, BookId, BookStatus, BookTexts, Character
from livingpaper.domain.scenery import read_scenery, scenery_document

# 2 added the story of the book (storySummary). 3: the id is a slug of the title instead of 32 hexadecimal characters. 4 added the
# short summary of the plot (plotSummary), and the passages in the file of an export or an example (passageIndex).
CURRENT_SCHEMA_VERSION = 4
OLDEST_SCHEMA_VERSION = 1

# A whole number as .NET reads it (Int32): a bigger one is not a number of ours.
Int32 = Annotated[int, Field(ge=-(2**31), le=2**31 - 1)]

_LANGUAGE = re.compile(r"[a-z]{2}")


class _Shape(BaseModel):
    # Unknown fields are ignored (a newer version may add some); the names are the camelCase of the file.
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, strict=True, extra="ignore")


class _CharacterShape(_Shape):
    position: Int32 = 0
    name: str | None = None
    short_description: str | None = None
    chat_profile: str | None = None


class _TranslatedCharacterShape(_Shape):
    position: Int32 = 0
    short_description: str | None = None


class _TranslationShape(_Shape):
    summary: str | None = None
    characters: list[_TranslatedCharacterShape] | None = None


class _SceneShape(_Shape):
    summary: str | None = None
    present: list[str | None] | None = None


class _PassageShape(_Shape):
    number: Int32 = 0
    text: str | None = None
    scenes: list[_SceneShape | None] | None = None
    vector: str | None = None


class _PassageIndexShape(_Shape):
    model: str | None = None
    vector_size: Int32 | None = None
    passages: list[_PassageShape | None] | None = None


class _BookShape(_Shape):
    schema_version: Int32 = 0
    id: str | None = None
    title: str | None = None
    file_name: str | None = None
    summary: str | None = None
    story_summary: str | None = None
    story_summary_partial: bool | None = None
    plot_summary: str | None = None
    status: str | None = None
    parts_done: Int32 = 0
    parts_total: Int32 = 0
    profiles_done: Int32 = 0
    profiles_total: Int32 = 0
    story_try: Int32 | None = None
    story_tries: Int32 | None = None
    story_written: bool | None = None
    error_code: str | None = None
    error_detail: str | None = None
    provider_name: str | None = None
    model: str | None = None
    parts_skipped: Int32 = 0
    input_tokens: Int32 = 0
    cached_input_tokens: Int32 = 0
    output_tokens: Int32 = 0
    embedding_tokens: Int32 | None = None
    index_done: Int32 | None = None
    index_total: Int32 | None = None
    index_error_code: str | None = None
    sent_at: str | None = None
    started_at: str | None = None
    updated_at: str | None = None
    finished_at: str | None = None
    characters: list[_CharacterShape | None] | None = None
    translations: dict[str, _TranslationShape] | None = None
    # Read by read_scenery, which keeps what it knows: a wrong word in a picture is no reason to refuse a book.
    scenery: Any = None
    passage_index: _PassageIndexShape | None = None


class BookFileError(Exception):
    """The file is not an acceptable book. reason is a short technical text, never a passage of the book."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ParsedBookFile:
    book: Book
    # The passages as written in the file (an export or an example), their types checked; their meaning is checked by
    # passage_set_from_index when they are used. None for the books of the library, which keep their passages in data/rag.db.
    passage_index: dict[str, Any] | None


def parse_book_file(content: bytes, expected_id: BookId) -> ParsedBookFile:
    """The book of a file, or BookFileError. The id in the file must be the one in its name: a copied or renamed file is not
    trusted."""
    try:
        raw = json.loads(content, parse_constant=_refuse_constant)
    except (ValueError, UnicodeDecodeError):
        raise BookFileError("the file is not valid JSON for a book") from None
    if raw is None:
        raise BookFileError("the file is empty")
    if not isinstance(raw, dict):
        raise BookFileError("the file is not valid JSON for a book")
    try:
        shape = _BookShape.model_validate(raw)
        moments = [_parse_timestamp(text) for text in (shape.sent_at, shape.started_at, shape.updated_at, shape.finished_at)]
    except (ValidationError, ValueError):
        raise BookFileError("the file is not valid JSON for a book") from None
    book = _to_book(shape, moments, expected_id)
    passage_index = raw.get("passageIndex") if shape.passage_index is not None else None
    return ParsedBookFile(book, passage_index)


class ExportFileRefusedError(Exception):
    """Why the file of an export cannot be imported. kind: "notJson", "newerVersion", "unknownVersion" or "invalid"; detail: the
    field at fault, for "invalid"."""

    def __init__(self, kind: str, detail: str | None = None) -> None:
        super().__init__(kind if detail is None else f"{kind}: {detail}")
        self.kind = kind
        self.detail = detail


def parse_export(content: bytes, max_book_bytes: int) -> ParsedBookFile:
    """The book of a file that someone sent, its address taken from the file (JsonBookArchive.Parse in .NET). The book, passages
    and vectors left aside, must fit within max_book_bytes, as it does once saved in the library. Raises ExportFileRefusedError."""
    try:
        raw = json.loads(content, parse_constant=_refuse_constant)
        if not isinstance(raw, dict):
            raise ValueError("not an object")
        shape = _BookShape.model_validate(raw)
        moments = [_parse_timestamp(text) for text in (shape.sent_at, shape.started_at, shape.updated_at, shape.finished_at)]
    except (ValueError, UnicodeDecodeError, ValidationError):
        raise ExportFileRefusedError("notJson") from None
    if shape.schema_version > CURRENT_SCHEMA_VERSION:
        raise ExportFileRefusedError("newerVersion")
    if shape.schema_version < OLDEST_SCHEMA_VERSION:
        raise ExportFileRefusedError("unknownVersion")
    without_passages = {name: value for name, value in raw.items() if name != "passageIndex"}
    size = len(content) if "passageIndex" not in raw else len(json.dumps(without_passages, ensure_ascii=False, indent=2).encode())
    if size > max_book_bytes:
        raise ExportFileRefusedError("tooLarge")
    book_id = BookId.try_parse(shape.id)
    if book_id is None:
        raise ExportFileRefusedError("invalid", "id")
    try:
        book = _to_book(shape, moments, book_id)
    except BookFileError as error:
        raise ExportFileRefusedError("invalid", error.reason) from None
    passage_index = raw.get("passageIndex") if shape.passage_index is not None else None
    return ParsedBookFile(book, passage_index)


def book_from_json(content: bytes, expected_id: BookId) -> Book:
    return parse_book_file(content, expected_id).book


def _to_book(shape: _BookShape, moments: list[datetime | None], expected_id: BookId) -> Book:
    sent_at, started_at, updated_at, finished_at = moments
    if not OLDEST_SCHEMA_VERSION <= shape.schema_version <= CURRENT_SCHEMA_VERSION:
        raise BookFileError(f"unsupported schemaVersion {shape.schema_version}")
    book_id = BookId.try_parse(shape.id)
    if book_id is None or book_id != expected_id:
        raise BookFileError("the id in the file does not match its name")
    if shape.title is None or shape.file_name is None or sent_at is None or updated_at is None or shape.characters is None:
        raise BookFileError("a required field is missing")
    if shape.status not in {status.value for status in BookStatus}:
        raise BookFileError("unknown status")
    numbers = [
        shape.parts_done,
        shape.parts_total,
        shape.parts_skipped,
        shape.profiles_done,
        shape.profiles_total,
        shape.story_try or 0,
        shape.story_tries or 0,
        shape.input_tokens,
        shape.cached_input_tokens,
        shape.output_tokens,
        shape.embedding_tokens or 0,
        shape.index_done or 0,
        shape.index_total or 0,
    ]
    if any(number < 0 for number in numbers) or any(
        character is None or character.position < 1 for character in shape.characters
    ):
        raise BookFileError("a number is out of range")

    book = Book(
        id=book_id,
        title=shape.title,
        file_name=shape.file_name,
        sent_at=sent_at,
        summary=shape.summary,
        story_summary=shape.story_summary,
        story_summary_partial=shape.story_summary_partial is True,
        plot_summary=shape.plot_summary,
        status=BookStatus(shape.status),
        parts_done=shape.parts_done,
        parts_total=shape.parts_total,
        profiles_done=shape.profiles_done,
        profiles_total=shape.profiles_total,
        story_try=shape.story_try or 0,
        story_tries=shape.story_tries or 0,
        story_written=shape.story_written is True,
        error_code=shape.error_code,
        error_detail=shape.error_detail,
        provider_name=shape.provider_name,
        model=shape.model,
        parts_skipped=shape.parts_skipped,
        input_tokens=shape.input_tokens,
        cached_input_tokens=shape.cached_input_tokens,
        output_tokens=shape.output_tokens,
        embedding_tokens=shape.embedding_tokens or 0,
        index_done=shape.index_done or 0,
        index_total=shape.index_total or 0,
        index_error_code=shape.index_error_code,
        started_at=started_at,
        updated_at=updated_at,
        finished_at=finished_at,
        characters=[
            Character(c.position, c.name or "", c.short_description or "", c.chat_profile or "") for c in shape.characters if c
        ],
    )
    book.translations = _translations(shape, book)
    book.scenery = read_scenery(shape.scenery, [character.position for character in book.characters])
    violations = book.find_limit_violations()
    if violations:
        raise BookFileError(f"text longer than allowed: {', '.join(violations)}")
    return book


def _translations(shape: _BookShape, book: Book) -> dict[str, BookTexts]:
    positions = {character.position for character in book.characters}
    translations: dict[str, BookTexts] = {}
    for language, texts in (shape.translations or {}).items():
        if not _LANGUAGE.fullmatch(language) or language == SOURCE_LANGUAGE:
            raise BookFileError("translations: unknown language")
        descriptions = {item.position: item.short_description for item in texts.characters or [] if item.short_description}
        if not descriptions.keys() <= positions:
            raise BookFileError("translations: a character that is not in the book")
        translations[language] = BookTexts(texts.summary or None, descriptions)
    return translations


def _translations_document(book: Book) -> dict[str, Any] | None:
    return {
        language: {
            **({"summary": texts.summary} if texts.summary else {}),
            "characters": [
                {"position": position, "shortDescription": text} for position, text in sorted(texts.descriptions.items())
            ],
        }
        for language, texts in book.translations.items()
    } or None


def book_to_document(book: Book, passage_index: dict[str, Any] | None = None) -> dict[str, Any]:
    """The JSON of a book, field by field in the order of the .NET version. A value that is null, or a flag or counter that says
    nothing (false, 0), is left out, as .NET leaves it out."""
    fields: list[tuple[str, object]] = [
        ("schemaVersion", CURRENT_SCHEMA_VERSION),
        ("id", str(book.id)),
        ("title", book.title),
        ("fileName", book.file_name),
        ("summary", book.summary),
        ("storySummary", book.story_summary),
        ("storySummaryPartial", True if book.story_summary_partial else None),
        ("plotSummary", book.plot_summary),
        ("status", book.status.value),
        ("partsDone", book.parts_done),
        ("partsTotal", book.parts_total),
        ("profilesDone", book.profiles_done),
        ("profilesTotal", book.profiles_total),
        ("storyTry", book.story_try or None),
        ("storyTries", book.story_tries or None),
        ("storyWritten", True if book.story_written else None),
        ("errorCode", book.error_code),
        ("errorDetail", book.error_detail),
        ("providerName", book.provider_name),
        ("model", book.model),
        ("partsSkipped", book.parts_skipped),
        ("inputTokens", book.input_tokens),
        ("cachedInputTokens", book.cached_input_tokens),
        ("outputTokens", book.output_tokens),
        ("embeddingTokens", book.embedding_tokens or None),
        ("indexDone", book.index_done or None),
        ("indexTotal", book.index_total or None),
        ("indexErrorCode", book.index_error_code),
        ("sentAt", format_timestamp(book.sent_at)),
        ("startedAt", format_timestamp(book.started_at) if book.started_at else None),
        ("updatedAt", format_timestamp(book.updated_at) if book.updated_at else None),
        ("finishedAt", format_timestamp(book.finished_at) if book.finished_at else None),
        (
            "characters",
            [
                {"position": c.position, "name": c.name, "shortDescription": c.short_description, "chatProfile": c.chat_profile}
                for c in book.characters
            ],
        ),
        ("translations", _translations_document(book)),
        ("scenery", scenery_document(book.scenery) if book.scenery else None),
        ("passageIndex", passage_index),
    ]
    return {name: value for name, value in fields if value is not None}


def book_to_json(book: Book, passage_index: dict[str, Any] | None = None) -> bytes:
    """Indented, with letters with accents written as they are (readable, and the same content as .NET writes)."""
    return json.dumps(book_to_document(book, passage_index), ensure_ascii=False, indent=2).encode("utf-8")


# ---- Moments: written as .NET writes a DateTimeOffset ----

_FRACTION = re.compile(r"(\.\d{1,6})\d*")


def format_timestamp(moment: datetime) -> str:
    """2026-11-26T21:10:35.23861+00:00: the offset always, the fraction of a second without its trailing zeros, none when zero."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    text = moment.isoformat(timespec="microseconds")
    date, rest = text[:19], text[19:]
    fraction, offset = rest[:7], rest[7:]
    fraction = fraction.rstrip("0").rstrip(".")
    return f"{date}{fraction}{offset}"


def _parse_timestamp(text: str | None) -> datetime | None:
    """.NET writes up to 7 digits after the second, Python keeps 6: the seventh (a tenth of a microsecond) is dropped. A moment
    without offset is taken as UTC."""
    if text is None:
        return None
    if "T" not in text:
        raise ValueError("not a moment")
    moment = datetime.fromisoformat(_FRACTION.sub(r"\1", text, count=1))
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _refuse_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")

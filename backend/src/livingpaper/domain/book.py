"""A book sent to LivingPaper, with the result of its analysis. The text of the book itself is never kept."""

import re
import unicodedata
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum

from livingpaper.domain.limits import BookLimits, CharacterLimits, text_length
from livingpaper.domain.scenery import Scenery

_SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
# The analysis writes in English, whatever the language of the book.
SOURCE_LANGUAGE = "en"
_OLD_IDENTIFIER = re.compile(r"[0-9a-f]{32}")


@dataclass(frozen=True, order=True)
class BookId:
    """A book's identifier, and its address (/books/cyrano-de-bergerac). It is the name of the book's file (data/books/{id}.json)
    and can come from a URL or an import, so the only accepted form is a slug: lowercase letters and digits separated by single
    hyphens, 80 characters at most. No path, no separator, no dot. Before 0.3.0 an id was 32 hexadecimal characters; that form is
    still a valid slug, so older files and exports are still read."""

    value: str

    MAX_LENGTH = 80
    MAX_TITLE_SLUG_LENGTH = 60

    def __str__(self) -> str:
        return self.value

    @classmethod
    def new(cls) -> "BookId":
        """The old random form, kept for books created before the slugs. New books get from_title."""
        return cls(uuid.uuid4().hex)

    @classmethod
    def from_title(cls, title: str, is_taken: Callable[[str], bool]) -> "BookId":
        """The slug of the title, made unique by a number (-2, -3, ...) when is_taken says it is already used."""
        slug = _slugify(title)
        if not is_taken(slug):
            return cls(slug)
        number = 2
        while True:
            suffix = f"-{number}"
            candidate = slug[: cls.MAX_LENGTH - len(suffix)].rstrip("-") + suffix
            if not is_taken(candidate):
                return cls(candidate)
            number += 1

    @classmethod
    def try_parse(cls, text: str | None) -> "BookId | None":
        if not text or len(text) > cls.MAX_LENGTH or not _SLUG.fullmatch(text) or text == "0" * 32:
            return None
        return cls(text)

    @classmethod
    def parse(cls, text: str) -> "BookId":
        parsed = cls.try_parse(text)
        if parsed is None:
            raise ValueError("This is not a book identifier.")
        return parsed

    @property
    def is_old_identifier(self) -> bool:
        """True for the 32 hexadecimal characters of the versions before the slugs: such a book is given a slug when it is migrated
        or imported."""
        return bool(_OLD_IDENTIFIER.fullmatch(self.value))


def _slugify(title: str) -> str:
    """Letters and digits of the title, accents removed, anything else a hyphen, never two in a row. "book" when nothing is left."""
    slug: list[str] = []
    for character in unicodedata.normalize("NFD", title or ""):
        if "a" <= character <= "z" or "0" <= character <= "9":
            slug.append(character)
        elif "A" <= character <= "Z":
            slug.append(character.lower())
        elif unicodedata.category(character) != "Mn" and slug and slug[-1] != "-":
            slug.append("-")
    text = "".join(slug)[: BookId.MAX_TITLE_SLUG_LENGTH].strip("-")
    return text or "book"


class BookStatus(StrEnum):
    """Where a book's analysis is. Stored as text in the book's JSON file (the names of .NET), so it stays readable and portable."""

    WAITING = "Waiting"
    RUNNING = "Running"
    FAILED = "Failed"
    DONE = "Done"


@dataclass(frozen=True)
class Character:
    """One character found by the analysis. Texts are in English whatever the book's language. Position 1 is the most important."""

    position: int
    name: str
    short_description: str
    chat_profile: str


@dataclass(frozen=True)
class BookTexts:
    """The summary of a book and the short descriptions of its characters (by position) in a language other than English."""

    summary: str | None
    descriptions: Mapping[int, str]


@dataclass(frozen=True)
class Told:
    """A text as a reader gets it, and the language it is in: English when it has no translation."""

    text: str
    language: str


@dataclass
class Book:
    id: BookId
    # The title read from the file, or the file name when it has none.
    title: str
    file_name: str
    sent_at: datetime
    # The book's era, place and tone, written by the analysis. None until the analysis has produced it.
    summary: str | None = None
    # The story of the book, scene by scene, with who is present in each: what a character knows of the plot when it chats.
    story_summary: str | None = None
    # True when some parts of the book gave no scenes (refused by the content filter, or only simple notes): the story has holes.
    story_summary_partial: bool = False
    # The plot of the book in a few hundred words, ending included: given to a character that chats with passages of the book.
    plot_summary: str | None = None
    status: BookStatus = BookStatus.WAITING
    # Where the analysis is, as the page shows it: "part 3 of 8", then "profile 4 of 10".
    parts_done: int = 0
    parts_total: int = 0
    profiles_done: int = 0
    profiles_total: int = 0
    # While the story is being written: which try it is at, out of how many at most. Both 0 when it is not being written.
    story_try: int = 0
    story_tries: int = 0
    # True while the analysis runs once the story and the summary are written, so the page can say that step is done.
    story_written: bool = False
    # Set when the status is Failed: a stable key the interface translates, and a short technical text in English that never
    # holds a secret or a passage of the book.
    error_code: str | None = None
    error_detail: str | None = None
    # The provider and the model that ran the analysis (never its key).
    provider_name: str | None = None
    model: str | None = None
    # How many parts the content filter refused even with simple notes: left out of the analysis, and the page says so.
    parts_skipped: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    # The tokens of the vectors of the passages, when the provider reports them.
    embedding_tokens: int = 0
    # While the passages are turned into vectors: how many are done, out of how many. Both 0 the rest of the time.
    index_done: int = 0
    index_total: int = 0
    # Why the passages have no vectors, as a stable key the interface translates.
    index_error_code: str | None = None
    # When the analysis last started (a retry starts it again). With finished_at it gives the duration of the analysis.
    started_at: datetime | None = None
    # Moved at every step. A waiting or running book not updated for 10 minutes is shown as interrupted.
    updated_at: datetime | None = None
    finished_at: datetime | None = None
    characters: list[Character] = field(default_factory=list)
    # The texts shown on the pages, by language ("fr"). English stays the source: the characters chat with the English texts.
    translations: dict[str, BookTexts] = field(default_factory=dict)
    # How its pages are drawn. None: the program chooses a simple scenery (see domain/scenery.py).
    scenery: Scenery | None = None

    def __post_init__(self) -> None:
        if self.updated_at is None:
            self.updated_at = self.sent_at

    def summary_in(self, language: str) -> Told | None:
        translated = self.translations.get(language)
        if translated is not None and translated.summary:
            return Told(translated.summary, language)
        return Told(self.summary, SOURCE_LANGUAGE) if self.summary else None

    def description_in(self, character: Character, language: str) -> Told:
        translated = self.translations.get(language)
        text = None if translated is None else translated.descriptions.get(character.position)
        return Told(text, language) if text else Told(character.short_description, SOURCE_LANGUAGE)

    def is_told_in(self, language: str) -> bool:
        """Nothing falls back to English."""
        if language == SOURCE_LANGUAGE:
            return True
        summary = self.summary_in(language)
        return (summary is None or summary.language == language) and all(
            self.description_in(character, language).language == language for character in self.characters
        )

    def forget_description(self, position: int) -> None:
        """The English text changed: its translations say something else now."""
        self.translations = {
            language: replace(texts, descriptions={key: text for key, text in texts.descriptions.items() if key != position})
            for language, texts in self.translations.items()
        }

    def find_limit_violations(self) -> list[str]:
        """The fields whose text is longer than allowed, named as in the JSON file. Empty when the book is acceptable."""
        violations: list[str] = []

        def check(name: str, text: str | None, maximum: int) -> None:
            if text is not None and text_length(text) > maximum:
                violations.append(name)

        check("title", self.title, BookLimits.TITLE)
        check("fileName", self.file_name, BookLimits.FILE_NAME)
        check("summary", self.summary, CharacterLimits.SUMMARY)
        check("storySummary", self.story_summary, CharacterLimits.STORY_SUMMARY)
        check("plotSummary", self.plot_summary, CharacterLimits.PLOT_SUMMARY)
        check("errorDetail", self.error_detail, BookLimits.ERROR_DETAIL)
        check("indexErrorCode", self.index_error_code, BookLimits.ERROR_DETAIL)
        check("providerName", self.provider_name, BookLimits.PROVIDER_NAME)
        check("model", self.model, BookLimits.MODEL_NAME)
        if len(self.characters) > BookLimits.MAX_CHARACTERS:
            violations.append("characters")
        for index, character in enumerate(self.characters):
            check(f"characters[{index}].name", character.name, CharacterLimits.NAME)
            check(f"characters[{index}].shortDescription", character.short_description, CharacterLimits.SHORT_DESCRIPTION)
            check(f"characters[{index}].chatProfile", character.chat_profile, CharacterLimits.CHAT_PROFILE)
        if len(self.translations) > BookLimits.MAX_TRANSLATIONS:
            violations.append("translations")
        for language, texts in self.translations.items():
            check(f"translations.{language}.summary", texts.summary, CharacterLimits.TRANSLATED_SUMMARY)
            for position, text in texts.descriptions.items():
                check(f"translations.{language}.characters[{position}]", text, CharacterLimits.TRANSLATED_DESCRIPTION)
        return violations

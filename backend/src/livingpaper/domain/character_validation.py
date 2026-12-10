"""The rules a character sheet must follow when the user changes it. The limits are those the analysis already applies to what the
model writes, so a sheet edited by hand is never longer than one written by the model."""

import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

from livingpaper.domain.errors import FieldError
from livingpaper.domain.limits import CharacterLimits, text_length


class CharacterErrors:
    """The codes of FieldError for a character sheet. The interface turns each into a sentence."""

    REQUIRED = "required"
    TOO_LONG = "too_long"
    # A control character (a name or a description may not hold a line break; the profile may, but nothing else).
    INVALID_CHARACTERS = "invalid_characters"
    # Another character of the book already has this name.
    TAKEN = "taken"


@dataclass(frozen=True)
class CharacterDraft:
    """What the user typed to change a character sheet, before it is validated. Any field can be missing."""

    name: str | None
    short_description: str | None
    chat_profile: str | None

    def normalized(self) -> "CharacterDraft":
        """The spaces around removed, missing fields empty. The profile keeps its paragraphs, with one kind of line break."""
        profile = (self.chat_profile or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        return CharacterDraft((self.name or "").strip(), (self.short_description or "").strip(), profile)


def validate_character(draft: CharacterDraft, other_names: Iterable[str]) -> list[FieldError]:
    """other_names: the names of the other characters of the book, to refuse a duplicate (ignoring case and the spaces around).
    The errors come in the order of the form: name, short description, profile."""
    normalized = draft.normalized()
    name, description, profile = normalized.name or "", normalized.short_description or "", normalized.chat_profile or ""
    errors: list[FieldError] = []

    name_error = _check_text(name, CharacterLimits.NAME, allow_line_breaks=False) or _check_taken(name, other_names)
    for field, code in [
        ("name", name_error),
        ("shortDescription", _check_text(description, CharacterLimits.SHORT_DESCRIPTION, allow_line_breaks=False)),
        ("chatProfile", _check_text(profile, CharacterLimits.CHAT_PROFILE, allow_line_breaks=True)),
    ]:
        if code is not None:
            errors.append(FieldError(field, code))
    return errors


def _check_text(text: str, maximum: int, *, allow_line_breaks: bool) -> str | None:
    if not text:
        return CharacterErrors.REQUIRED
    if text_length(text) > maximum:
        return CharacterErrors.TOO_LONG
    if any(unicodedata.category(character) == "Cc" and not (allow_line_breaks and character == "\n") for character in text):
        return CharacterErrors.INVALID_CHARACTERS
    return None


def _check_taken(name: str, other_names: Iterable[str]) -> str | None:
    wanted = name.casefold()
    return CharacterErrors.TAKEN if any((other or "").strip().casefold() == wanted for other in other_names) else None

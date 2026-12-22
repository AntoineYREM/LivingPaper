"""The rules of a student name and of a 4-digit code."""

import unicodedata

CODE_LENGTH = 4
LOCK_AFTER = 5
LOCK_MINUTES = 15
IP_LOCK_AFTER = 20
IP_WINDOW_MINUTES = 15
SESSION_HOURS = 12
KEEP_DAYS = 365
MAX_FIRST_NAME = 40


class NameProblem:
    EMPTY = "empty"
    INITIAL = "initial"
    INVALID = "invalid"


def fold_name(name: str) -> str:
    """Case, accents and extra spaces ignored, so two writings of one name compare equal."""
    collapsed = " ".join(name.split())
    decomposed = unicodedata.normalize("NFD", collapsed)
    stripped = "".join(character for character in decomposed if unicodedata.category(character) != "Mn")
    return stripped.casefold()


def parse_student_name(name: str) -> tuple[str, str] | str:
    """The stored name and its key, or a NameProblem. A full family name asks for the initial only."""
    collapsed = " ".join(name.split())
    if not collapsed:
        return NameProblem.EMPTY
    parts = collapsed.split(" ")
    if len(parts) < 2:
        return NameProblem.INVALID
    initial = parts[-1]
    first = " ".join(parts[:-1])
    letters = initial[:-1] if initial.endswith(".") else initial
    if not letters.isalpha() or not (1 <= len(letters) <= 2):
        if letters.isalpha() and len(letters) >= 3:
            return NameProblem.INITIAL
        return NameProblem.INVALID
    if not _first_name_ok(first):
        return NameProblem.INVALID
    stored = f"{first} {letters[0].upper()}{letters[1:].lower()}."
    return stored, fold_name(stored)


def code_is_valid(code: str) -> bool:
    # isdigit alone accepts digits of other alphabets, which compare_digest refuses with an error.
    return len(code) == CODE_LENGTH and code.isascii() and code.isdigit()


def _first_name_ok(first: str) -> bool:
    if not (1 <= len(first) <= MAX_FIRST_NAME):
        return False
    for character in first:
        if character in {" ", "-", "'", "’"}:
            continue
        if not character.isalpha():
            return False
    return first[0].isalpha() and first[-1].isalpha()

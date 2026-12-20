"""The rules of a teacher request: lengths, and no line break that could enter an e-mail header."""

from livingpaper.domain.mail import header_is_safe
from livingpaper.domain.teachers import MAX_NAME, MAX_SCHOOL, name_is_valid, school_is_valid


def test_a_name_and_a_school_of_ordinary_length_are_accepted() -> None:
    assert name_is_valid("Ada Lovelace")
    assert school_is_valid("West School")


def test_an_empty_or_too_long_name_or_school_is_refused() -> None:
    assert not name_is_valid("")
    assert not name_is_valid("   ")
    assert not name_is_valid("A" * (MAX_NAME + 1))
    assert not school_is_valid("")
    assert not school_is_valid("S" * (MAX_SCHOOL + 1))


def test_a_name_or_a_school_with_a_line_break_is_refused() -> None:
    assert not header_is_safe("Ada\nBcc: spy@example.com")
    assert not name_is_valid("Ada\nLovelace")
    assert not school_is_valid("West\rSchool")

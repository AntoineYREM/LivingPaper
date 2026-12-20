"""The rules of a class: its name, its code, and the default limits."""

from livingpaper.domain.classes import (
    CODE_ALPHABET,
    CODE_LENGTH,
    DEFAULT_CLASSES_PER_TEACHER,
    DEFAULT_STUDENTS_PER_CLASS,
    code_is_valid,
    name_is_valid,
)


def test_a_class_name_is_kept_when_it_has_one_to_one_hundred_characters() -> None:
    assert name_is_valid("4e B")
    assert name_is_valid("  4e B  ")
    assert not name_is_valid("")
    assert not name_is_valid("   ")
    assert not name_is_valid("x" * 101)


def test_a_class_code_has_six_characters_and_no_look_alikes() -> None:
    assert CODE_LENGTH == 6
    assert "O" not in CODE_ALPHABET
    assert "0" not in CODE_ALPHABET
    assert "I" not in CODE_ALPHABET
    assert "1" not in CODE_ALPHABET
    assert code_is_valid("K7M4QX")
    assert not code_is_valid("K7M4Q")
    assert not code_is_valid("K7M4QO")
    assert not code_is_valid("K7M4Q0")
    assert not code_is_valid("K7M4QI")
    assert not code_is_valid("K7M4Q1")


def test_the_default_limits_are_ten_classes_and_forty_students() -> None:
    assert DEFAULT_CLASSES_PER_TEACHER == 10
    assert DEFAULT_STUDENTS_PER_CLASS == 40

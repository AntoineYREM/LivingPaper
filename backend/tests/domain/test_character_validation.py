import pytest

from livingpaper.domain.character_validation import CharacterDraft, CharacterErrors, validate_character
from livingpaper.domain.errors import FieldError
from livingpaper.domain.limits import CharacterLimits

OTHERS = ["Toinette", "  Béline "]


def valid(**changes: str | None) -> CharacterDraft:
    values: dict[str, str | None] = {
        "name": "Argan",
        "short_description": "The imaginary invalid.",
        "chat_profile": "I am Argan.",
    }
    values.update(changes)
    return CharacterDraft(**values)


def validate(draft: CharacterDraft) -> list[FieldError]:
    return validate_character(draft, OTHERS)


def test_a_valid_sheet_has_no_error() -> None:
    assert validate(valid()) == []


def test_the_profile_may_hold_line_breaks_of_either_kind() -> None:
    assert validate(valid(chat_profile="One.\r\n\r\nTwo.\rThree.\nFour.")) == []


@pytest.mark.parametrize("empty", [None, "", "   ", "\n"])
def test_every_text_is_required(empty: str | None) -> None:
    errors = validate(CharacterDraft(empty, empty, empty))

    assert errors == [
        FieldError("name", CharacterErrors.REQUIRED),
        FieldError("shortDescription", CharacterErrors.REQUIRED),
        FieldError("chatProfile", CharacterErrors.REQUIRED),
    ]


def test_the_limits_are_those_of_the_analysis_and_exactly_the_limit_is_fine() -> None:
    at_limit = valid(
        name="n" * CharacterLimits.NAME,
        short_description="d" * CharacterLimits.SHORT_DESCRIPTION,
        chat_profile="p" * CharacterLimits.CHAT_PROFILE,
    )
    over = valid(
        name="n" * (CharacterLimits.NAME + 1),
        short_description="d" * (CharacterLimits.SHORT_DESCRIPTION + 1),
        chat_profile="p" * (CharacterLimits.CHAT_PROFILE + 1),
    )

    assert validate(at_limit) == []
    assert [error.code for error in validate(over)] == [CharacterErrors.TOO_LONG] * 3


def test_the_length_is_that_of_the_trimmed_text() -> None:
    assert validate(valid(name="  " + "n" * CharacterLimits.NAME + "  ")) == []


def test_a_name_and_a_description_cannot_hold_a_line_break_or_a_control_character() -> None:
    errors = validate(valid(name="Ar\ngan", short_description="The\timaginary"))

    assert errors == [
        FieldError("name", CharacterErrors.INVALID_CHARACTERS),
        FieldError("shortDescription", CharacterErrors.INVALID_CHARACTERS),
    ]


def test_the_profile_cannot_hold_a_control_character_other_than_a_line_break() -> None:
    assert validate(valid(chat_profile="I am\u0007 Argan.")) == [FieldError("chatProfile", CharacterErrors.INVALID_CHARACTERS)]


@pytest.mark.parametrize("name", ["Toinette", "toinette", " TOINETTE ", "béline"])
def test_a_name_of_another_character_is_refused_ignoring_case_and_spaces(name: str) -> None:
    assert validate(valid(name=name)) == [FieldError("name", CharacterErrors.TAKEN)]


def test_the_errors_never_hold_what_was_typed() -> None:
    errors = validate(valid(name="secret\nname"))

    assert all("secret" not in error.field and "secret" not in error.code for error in errors)


def test_a_draft_is_normalized_spaces_removed_line_breaks_alike() -> None:
    draft = CharacterDraft("  Argan ", None, " One.\r\nTwo.\rThree. ").normalized()

    assert draft == CharacterDraft("Argan", "", "One.\nTwo.\nThree.")

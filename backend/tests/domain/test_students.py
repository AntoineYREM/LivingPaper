"""A student name is a first name and an initial; names match when case, accents and spaces are ignored."""

from livingpaper.domain.students import NameProblem, fold_name, parse_student_name


def test_a_first_name_and_an_initial_are_accepted() -> None:
    parsed = parse_student_name("Julie M.")

    assert parsed == ("Julie M.", fold_name("Julie M."))


def test_a_second_letter_of_the_initial_is_allowed() -> None:
    parsed = parse_student_name("Julie Ma")

    assert parsed == ("Julie Ma.", fold_name("Julie Ma."))


def test_a_full_family_name_asks_for_the_initial_only() -> None:
    assert parse_student_name("Julie Martin") == NameProblem.INITIAL


def test_names_are_equal_when_case_accents_and_spaces_are_ignored() -> None:
    first = parse_student_name("julie m")
    second = parse_student_name("Julie  M.")
    third = parse_student_name("Júlie M")

    assert isinstance(first, tuple) and isinstance(second, tuple) and isinstance(third, tuple)
    assert first[1] == second[1] == third[1]


def test_a_first_name_alone_is_refused() -> None:
    assert parse_student_name("Julie") == NameProblem.INVALID

import logging

import pytest

from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.localizer import Localizer


def catalog() -> TranslationCatalog:
    return TranslationCatalog(
        {
            "en": {
                "hello": "Hello",
                "greeting": "Hi {name}",
                "two": "{a} and {b}",
                "only.en": "English only",
                "books.one": "{count} book",
                "books.other": "{count} books",
                "onlyOne.one": "{count} thing",
                "onlyOne.other": "{count} things",
            },
            "fr": {
                "hello": "Bonjour",
                "greeting": "Salut {name}",
                "books.one": "{count} livre",
                "books.other": "{count} livres",
            },
        }
    )


@pytest.mark.parametrize(("language", "expected"), [("en", "Hello"), ("fr", "Bonjour")])
def test_a_text_is_given_in_the_language_of_the_localizer(language: str, expected: str) -> None:
    assert Localizer(catalog(), language)("hello") == expected


def test_a_language_that_is_not_supported_is_treated_as_english() -> None:
    texts = Localizer(catalog(), "de")

    assert texts.language == "en"
    assert texts("hello") == "Hello"


def test_a_missing_text_falls_back_to_english_and_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    shared = catalog()
    with caplog.at_level(logging.WARNING):
        assert Localizer(shared, "fr")("only.en") == "English only"
        assert Localizer(shared, "fr")("only.en") == "English only"

    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "only.en" in warnings[0].getMessage()


def test_a_key_that_exists_nowhere_shows_the_key_and_is_logged_as_an_error(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        assert Localizer(catalog(), "en")("nowhere") == "nowhere"

    assert [record.levelno for record in caplog.records] == [logging.ERROR]


def test_a_different_missing_key_is_logged_too(caplog: pytest.LogCaptureFixture) -> None:
    texts = Localizer(catalog(), "en")
    with caplog.at_level(logging.ERROR):
        texts("first")
        texts("second")

    assert len(caplog.records) == 2


@pytest.mark.parametrize(("language", "expected"), [("en", "Hi Argan"), ("fr", "Salut Argan")])
def test_variables_are_replaced_by_their_name(language: str, expected: str) -> None:
    assert Localizer(catalog(), language)("greeting", name="Argan") == expected


def test_several_variables_are_replaced_and_unused_ones_ignored() -> None:
    assert Localizer(catalog(), "en")("two", a="x", b="y", c="z") == "x and y"


def test_a_value_is_never_replaced_again() -> None:
    assert Localizer(catalog(), "en")("two", a="{b}", b="y") == "{b} and y"


def test_numbers_and_nothing_are_accepted_as_values() -> None:
    assert Localizer(catalog(), "en")("two", a=3, b=None) == "3 and "


def test_a_variable_the_caller_did_not_give_keeps_the_placeholder_and_logs_an_error(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR):
        assert Localizer(catalog(), "en")("two", a="x") == "{a} and {b}"

    assert len(caplog.records) == 1


def test_a_text_missing_in_the_language_uses_the_english_text_with_its_variables() -> None:
    assert Localizer(catalog(), "fr")("two", a="x", b="y") == "x and y"


@pytest.mark.parametrize(
    ("language", "count", "expected"),
    [
        ("en", 0, "0 books"),
        ("en", 1, "1 book"),
        ("en", 2, "2 books"),
        ("en", 8, "8 books"),
        ("fr", 0, "0 livre"),
        ("fr", 1, "1 livre"),
        ("fr", 2, "2 livres"),
        ("fr", 8, "8 livres"),
    ],
)
def test_plural_chooses_the_form_of_the_language(language: str, count: int, expected: str) -> None:
    assert Localizer(catalog(), language).plural("books", count) == expected


def test_plural_writes_big_numbers_the_way_the_language_does() -> None:
    # The same as .NET with ICU: a comma in English, a narrow no-break space in French.
    assert Localizer(catalog(), "en").plural("books", 12345) == "12,345 books"
    assert Localizer(catalog(), "fr").plural("books", 12345) == "12 345 livres"


def test_plural_a_negative_count_is_a_plural() -> None:
    assert Localizer(catalog(), "en").plural("books", -1) == "-1 books"


def test_plural_a_form_missing_in_the_language_falls_back_to_english(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        assert Localizer(catalog(), "fr").plural("onlyOne", 1) == "1 thing"

    assert len(caplog.records) == 1


def test_english_is_required_because_it_is_the_fallback() -> None:
    with pytest.raises(ValueError, match="en"):
        TranslationCatalog({"fr": {"a": "b"}})

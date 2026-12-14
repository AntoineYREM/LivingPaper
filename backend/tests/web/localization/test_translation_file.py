import json

import pytest

from livingpaper.web.localization.translation_file import TranslationFileError, parse_translation_file


def test_a_valid_file_gives_its_pairs() -> None:
    texts = parse_translation_file('{ "home.tagline": "Chat.", "nav.settings": "Settings" }', "en.json")

    assert texts == {"home.tagline": "Chat.", "nav.settings": "Settings"}


def test_accents_quotation_marks_escapes_and_variables_are_kept() -> None:
    texts = parse_translation_file(r'{ "a": "Réglages « {name} » \"x\" é" }', "fr.json")

    assert texts["a"] == 'Réglages « {name} » "x" é'


def test_an_empty_object_is_an_empty_file() -> None:
    assert parse_translation_file("{}", "en.json") == {}


@pytest.mark.parametrize(
    "content",
    ["", "   ", "{ not json", "[]", "null", "42", '"text"', '{ "a": "x", }', '{ // comment\n "a": "x" }'],
)
def test_a_file_that_is_not_an_object_of_pairs_is_refused_naming_the_file(content: str) -> None:
    with pytest.raises(TranslationFileError) as error:
        parse_translation_file(content, "en.json")

    assert error.value.file_name == "en.json"
    assert str(error.value).startswith("en.json")


@pytest.mark.parametrize("value", ["42", "null", "true", '["x"]', '{ "b": "nested" }'])
def test_a_value_that_is_not_text_is_refused_naming_the_key(value: str) -> None:
    with pytest.raises(TranslationFileError) as error:
        parse_translation_file(f'{{ "a": {value} }}', "en.json")

    assert error.value.key == "a"


@pytest.mark.parametrize("value", ["", "   ", "\n"])
def test_an_empty_text_is_refused_naming_the_key(value: str) -> None:
    with pytest.raises(TranslationFileError) as error:
        parse_translation_file(json.dumps({"a": value}), "en.json")

    assert error.value.key == "a"


@pytest.mark.parametrize("value", ["<b>bold</b>", "a < b", "x > y", "<script>alert(1)</script>"])
def test_html_in_a_text_is_refused_because_texts_are_text(value: str) -> None:
    with pytest.raises(TranslationFileError) as error:
        parse_translation_file(json.dumps({"a": value}), "en.json")

    assert error.value.key == "a"
    assert value not in str(error.value)


@pytest.mark.parametrize("key", ["", " a", "a ", "a b", "a..b", ".a", "a.", "é", "a/b", "a-b", "a{b}"])
def test_a_key_not_made_of_letters_digits_underscores_and_single_dots_is_refused(key: str) -> None:
    with pytest.raises(TranslationFileError):
        parse_translation_file(json.dumps({key: "x"}), "en.json")


@pytest.mark.parametrize(
    "key", ["home", "home.tagline", "layout.skipToContent", "settings.error.name_taken", "book.characters.one", "a1.b2"]
)
def test_a_dotted_key_is_accepted(key: str) -> None:
    assert parse_translation_file(json.dumps({key: "x"}), "en.json") == {key: "x"}


def test_a_twice_defined_key_is_refused_because_the_second_would_silently_win() -> None:
    with pytest.raises(TranslationFileError) as error:
        parse_translation_file('{ "a": "one", "a": "two" }', "en.json")

    assert error.value.key == "a"


def test_keys_are_case_sensitive() -> None:
    assert parse_translation_file('{ "a": "one", "A": "two" }', "en.json") == {"a": "one", "A": "two"}


def test_the_error_never_contains_a_value() -> None:
    with pytest.raises(TranslationFileError) as error:
        parse_translation_file('{ "a": "secret <value>" }', "en.json")

    assert "secret" not in str(error.value)

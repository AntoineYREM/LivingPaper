import pytest

from livingpaper.domain.template import Template


def test_the_variables_are_found_once_in_order_of_first_appearance() -> None:
    template = Template.parse("{b} and {a}, then {b} again")

    assert template.variable_names == ("b", "a")


def test_text_between_braces_that_is_not_a_name_stays_plain_text() -> None:
    template = Template.parse('Answer {"characters": [1]} for {bookTitle}, not { x } nor {1a} nor {a-b}')

    assert template.variable_names == ("bookTitle",)
    assert template.render({"bookTitle": "Cyrano"}) == 'Answer {"characters": [1]} for Cyrano, not { x } nor {1a} nor {a-b}'


def test_a_value_is_never_searched_again_for_placeholders() -> None:
    template = Template.parse("{a} {b}")

    assert template.render({"a": "{b}", "b": "x"}) == "{b} x"


def test_a_missing_value_names_the_variable_never_a_value() -> None:
    template = Template.parse("{name} wrote {secret}")

    with pytest.raises(KeyError, match="secret") as error:
        template.render({"name": "hidden value"})
    assert "hidden value" not in str(error.value)


def test_the_unknown_variables_are_the_ones_not_allowed() -> None:
    template = Template.parse("{bookTitle} {profile} {other}")

    assert template.find_unknown_variables(["bookTitle", "profile"]) == ("other",)


@pytest.mark.parametrize("text", ["", "   ", "\n"])
def test_an_empty_template_is_refused(text: str) -> None:
    with pytest.raises(ValueError, match="empty"):
        Template.parse(text)

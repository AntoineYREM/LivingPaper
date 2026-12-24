"""PAPER-168: what the pages say to the script that draws the characters (web/drawings.py, js/drawings.js)."""

import json

import pytest

from livingpaper.domain.book import BookId
from livingpaper.domain.scenery import (
    FIGURE_WORDS,
    LANDSCAPE_WORDS,
    PALETTES,
    CharacterLook,
    CharacterWords,
    Landscape,
    Scenery,
    default_scenery,
)
from livingpaper.persistence.book_file import book_from_json
from livingpaper.web.drawings import _HEADS, drawn
from tests.samples import EXAMPLES, complete_book


def test_a_character_is_drawn_with_the_words_of_its_book_in_the_language_of_the_page() -> None:
    book = complete_book()
    argan, toinette = book.characters
    words = {
        "en": CharacterWords(role="Patient", opening=("I am ill.",), questions=("Are you?",)),
        "fr": CharacterWords("Argan le malade", "Malade", ("Je suis malade.",), ("Et vous ?",)),
    }
    book.scenery = Scenery(Landscape(sky="lune", seed=4), {1: CharacterLook("prune", {"nez": "grand"}, "balcon", words)})

    french, german = drawn(book, argan, "fr"), drawn(book, argan, "de")

    assert (french.name, french.role, french.opening) == ("Argan le malade", "Malade", ("Je suis malade.",))
    assert (german.name, german.role, german.questions) == ("Argan", "Patient", ("Are you?",))
    assert (french.palette, french.scene, french.place) == ("prune", "balcon", 0)
    assert json.loads(french.figure) == {"nez": "grand"}
    assert json.loads(french.landscape)["ciel"] == "lune" and json.loads(french.landscape)["graine"] == 4
    # A character that the scenery does not know is still drawn, in the same landscape.
    other = drawn(book, toinette, "fr")
    assert (other.name, other.role, other.opening, other.place) == ("Toinette", None, (), 1)
    assert other.landscape == french.landscape


def test_a_book_without_a_scenery_always_gets_the_same_simple_one() -> None:
    book = complete_book()
    plain = default_scenery(str(book.id), [1, 2])

    first, second = (drawn(book, character, "fr") for character in book.characters)

    assert (first.palette, second.palette) == (plain.looks[1].palette, plain.looks[2].palette)
    assert first.palette != second.palette
    assert first == drawn(book, book.characters[0], "fr")


@pytest.mark.parametrize("name", ["madame-bovary", "cyrano-de-bergerac", "alice-s-adventures-in-wonderland"])
def test_the_shipped_books_have_a_scenery_and_first_words_in_both_languages(name: str) -> None:
    book = book_from_json((EXAMPLES / f"{name}.json").read_bytes(), BookId.parse(name))

    assert book.scenery is not None and len(book.characters) == 10
    assert len({drawn(book, character, "en").palette for character in book.characters}) == 10
    assert drawn(book, book.characters[0], "en").scene
    for language in ("en", "fr"):
        for character in book.characters:
            shown = drawn(book, character, language)
            assert shown.role and len(shown.opening) == 2 and len(shown.questions) >= 2, (character.name, language)


def test_the_pictures_of_the_pages_only_use_words_the_kits_know() -> None:
    for name, (landscape, look) in _HEADS.items():
        assert look.palette in PALETTES, name
        assert landscape.sky in LANDSCAPE_WORDS["sky"] and landscape.horizon in LANDSCAPE_WORDS["horizon"], name
        assert landscape.subject in LANDSCAPE_WORDS["subject"] and landscape.foreground in LANDSCAPE_WORDS["foreground"], name
        assert set(landscape.companions) <= set(LANDSCAPE_WORDS["companions"]), name
        for part, word in look.figure.items():
            assert part == "taille" or word in FIGURE_WORDS[part], f"{name}: {part}"

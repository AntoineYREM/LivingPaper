"""The scenery of a book: what is kept of an untrusted document, and what the program chooses when there is none."""

import json

from livingpaper.domain.scenery import (
    FIGURE_WORDS,
    LANDSCAPE_WORDS,
    PALETTES,
    CharacterWords,
    Landscape,
    SceneryLimits,
    default_scenery,
    distinct_palettes,
    read_scenery,
    scenery_document,
    tidy,
)


def document() -> dict[str, object]:
    return {
        "landscape": {
            "sky": "nuages",
            "horizon": "toits",
            "subject": "demeure",
            "companions": ["lanterne", "maison"],
            "foreground": "balustrade",
            "year": 1640,
            "imaginary": False,
            "seed": 11,
        },
        "characters": [
            {
                "position": 1,
                "palette": "cobalt",
                "scene": "balcon",
                "figure": {"nez": "grand", "chapeau": "feutre", "taille": 1.0},
                "words": {
                    "en": {"role": "Poet", "opening": ["Stare at my nose."], "questions": ["Why the duel?"]},
                    "fr": {"name": "Cyrano", "role": "Poète", "opening": ["Mon nez."], "questions": []},
                },
            },
            {"position": 2, "palette": "rose", "figure": {}, "words": {}},
        ],
    }


def test_a_scenery_is_read_and_written_back_the_same() -> None:
    scenery = read_scenery(document(), [1, 2])

    assert scenery is not None
    assert scenery_document(scenery) == document()
    assert read_scenery(json.loads(json.dumps(scenery_document(scenery))), [1, 2]) == scenery


def test_there_is_no_scenery_without_a_landscape() -> None:
    nothing: tuple[object, ...] = (None, [], "text", {}, {"landscape": "sea"}, {"characters": []})
    for raw in nothing:
        assert read_scenery(raw, [1]) is None


def test_an_unknown_word_is_replaced_and_never_kept() -> None:
    raw = {
        "landscape": {
            "sky": "<svg>",
            "horizon": 3,
            "subject": ["mer"],
            "companions": ["rond", "rond", "x", None, "nu", "maison"],
            "foreground": None,
            "year": "1640",
            "imaginary": "yes",
            "seed": -4,
        },
        "characters": [
            {"position": 1, "palette": "gold", "scene": "elsewhere", "figure": {"nez": "huge", "onclick": "x", "taille": 40}},
            {"position": 9, "palette": "rose"},
            {"position": True},
            "text",
        ],
    }

    scenery = read_scenery(raw, [1])

    assert scenery is not None
    assert scenery.landscape == Landscape(companions=("rond", "nu"))
    assert list(scenery.looks) == [1]
    assert scenery.looks[1].palette in PALETTES
    assert scenery.looks[1].scene is None
    assert scenery.looks[1].figure == {"taille": 1.12}


def test_the_texts_are_one_line_and_cut() -> None:
    raw = document()
    characters = raw["characters"]
    assert isinstance(characters, list)
    characters[0]["words"] = {
        "en": {"role": "a" * 500, "opening": ["One\n two\x00", "", 4, "b " * 400], "questions": ["q"] * 20},
        "../x": {"role": "no"},
        "fr": "text",
    }

    scenery = read_scenery(raw, [1])

    assert scenery is not None
    words = scenery.looks[1].words
    assert list(words) == ["en"]
    assert words["en"].role == "A" + "a" * (SceneryLimits.ROLE - 1)
    assert words["en"].opening[0] == "One two"
    assert len(words["en"].opening) == 2
    assert len(words["en"].opening[1]) <= SceneryLimits.OPENING
    assert len(words["en"].questions) == 4


def test_each_character_has_its_own_palette_as_long_as_there_are_enough() -> None:
    assert distinct_palettes(["rose", "rose", None, "cobalt"])[0::3] == ["rose", "cobalt"]
    assert len(set(distinct_palettes(["rose"] * 16))) == 16
    assert len(distinct_palettes([None] * 50)) == 50


def test_the_punctuation_follows_the_language() -> None:
    assert tidy("C'est vous ? Oui !", "fr", 100) == "C\u2019est vous\u00a0? Oui\u00a0!"
    assert tidy(tidy("Quoi ?", "fr", 100), "fr", 100) == "Quoi\u00a0?"
    assert tidy("Is it you ?", "en", 100) == "Is it you?"
    assert tidy("  \n ", "en", 100) is None


def test_a_new_name_forgets_the_translated_ones_only() -> None:
    scenery = read_scenery(document(), [1, 2])
    assert scenery is not None

    renamed = scenery.without_name(1)

    assert renamed.looks[1].words["fr"] == CharacterWords(None, "Poète", ("Mon nez.",))
    assert renamed.looks[2] == scenery.looks[2]
    assert scenery.without_name(7) == scenery


def test_a_book_without_a_scenery_gets_a_simple_one_always_the_same() -> None:
    first, again = default_scenery("some-book", range(1, 11)), default_scenery("some-book", range(1, 11))

    assert first == again
    assert len({look.palette for look in first.looks.values()}) == 10
    assert len({default_scenery(f"book-{number}", [1]).landscape for number in range(40)}) > 20
    assert len(default_scenery("some-book", range(1, 51)).looks) == 50


def test_the_words_of_a_simple_scenery_are_words_of_the_kits() -> None:
    for number in range(60):
        scenery = default_scenery(f"book-{number}", range(1, 12))

        assert read_scenery(scenery_document(scenery), scenery.looks) == scenery
        assert scenery.landscape.sky in LANDSCAPE_WORDS["sky"]
        assert all(part in FIGURE_WORDS for look in scenery.looks.values() for part in look.figure)

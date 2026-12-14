"""A story longer than its limit is shortened scene by scene; it is never cut at the end, which would lose how the book ends
(StoryFitterTests in .NET)."""

import random

import pytest

from livingpaper.application.story_fitter import fit_story
from livingpaper.domain.limits import text_length


def scene(number: int, sentences: int = 3) -> str:
    told = "".join(
        f"In moment {sentence} of scene {number}, Emma walks to the window and says something to Charles about the town. "
        for sentence in range(1, sentences + 1)
    )
    return f"Scene {number}. {told}Present: Emma Bovary, Charles Bovary {number}."


def story(scenes: int, sentences: int = 3) -> str:
    return "\n\n".join(scene(number, sentences) for number in range(1, scenes + 1))


def test_a_story_within_the_limit_is_left_as_it_is() -> None:
    text = story(5)

    assert fit_story(text, len(text)) == text
    assert fit_story(text, 100_000) == text


def test_a_long_story_keeps_every_scene_its_present_characters_and_its_last_scene_whole() -> None:
    fitted = fit_story(story(80), 14_000)

    assert 9_000 < len(fitted) <= 14_000
    paragraphs = fitted.split("\n\n")
    assert len(paragraphs) == 80
    for number, paragraph in enumerate(paragraphs, start=1):
        assert paragraph.startswith(f"Scene {number}. In moment 1 of scene {number},")
        assert paragraph.endswith(f". Present: Emma Bovary, Charles Bovary {number}.")
    assert paragraphs[-1] == scene(80)


def test_short_scenes_stay_whole_the_long_ones_are_shortened_between_two_sentences() -> None:
    text = "\n\n".join([scene(1, 1), scene(2, 10), scene(3, 1), scene(4, 1)])

    paragraphs = fit_story(text, 900).split("\n\n")

    assert [paragraphs[0], paragraphs[2], paragraphs[3]] == [scene(1, 1), scene(3, 1), scene(4, 1)]
    assert len(paragraphs[1]) < len(scene(2, 10))
    assert paragraphs[1].endswith("about the town. Present: Emma Bovary, Charles Bovary 2.")


def test_a_long_list_of_characters_stays_with_its_scene() -> None:
    present = "Present: Emma Bovary, Charles Bovary, Homais, Canivet, Larivière, Bournisien, Félicité, Lestiboudois, Binet."
    text = "\n\n".join(f"Scene {number}. " + "Emma waits at the window. " * 12 + present for number in range(1, 21))

    paragraphs = fit_story(text, 4_000).split("\n\n")

    assert len(paragraphs) == 20
    assert all(paragraph.endswith(present) and "Emma waits" in paragraph for paragraph in paragraphs)


def test_a_scene_of_clauses_separated_by_semicolons_is_cut_at_one_of_them() -> None:
    text = "Scene 1. " + "Emma waits at the window; " * 20 + "Charles sleeps. Present: Emma.\n\nScene 2. The end. Present: Emma."

    assert fit_story(text, 300).split("\n\n")[0].endswith("Emma waits at the window. Present: Emma.")


def test_a_story_in_a_single_block_keeps_its_beginning_and_its_end() -> None:
    sentences = [f"Event number {number} happens to Emma in the town." for number in range(1, 401)]

    fitted = fit_story(" ".join(sentences), 8_000)

    assert len(fitted) <= 8_000
    assert fitted.startswith(sentences[0]) and fitted.endswith(sentences[-1])


@pytest.mark.parametrize("maximum", [200, 3_000])
def test_when_the_scenes_cannot_all_be_kept_the_beginning_and_the_end_stay(maximum: int) -> None:
    fitted = fit_story(story(500), maximum)

    assert len(fitted) <= maximum
    assert fitted.startswith("Scene 1.") and fitted.endswith("Charles Bovary 500.")


def test_a_text_with_no_space_nor_sentence_still_fits_keeps_its_end_and_never_halves_a_character() -> None:
    text = "a" + "\U00020000" * 3000 + "z"

    for maximum in (100, 101, 1000, 1001):
        fitted = fit_story(text, maximum)

        assert text_length(fitted) <= maximum
        assert fitted.endswith("z")
        assert fitted.encode("utf-8").decode("utf-8") == fitted


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_any_text_fits_the_limit_and_is_always_shortened_the_same_way(seed: int) -> None:
    pick = random.Random(seed)  # noqa: S311 - texts to test with, not a secret.
    pieces = ["word", " ", " ", " ", ". ", "; ", "\n", "\n\n", "Present: A, B.", "Scene 1. ", "x" * 700]
    text = "".join(pick.choice(pieces) for _ in range(3000))

    for maximum in (1, 50, 500, 5000):
        fitted = fit_story(text, maximum)

        assert text_length(fitted) <= maximum
        assert fit_story(text, maximum) == fitted

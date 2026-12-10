import pytest

from livingpaper.application.analysis_options import AnalysisOptions
from livingpaper.application.story_budget import count_words, story_words


@pytest.mark.parametrize(("text", "expected"), [("", 0), ("   ", 0), ("one", 1), ("Scene 1.  A  man\nwalks. Present: Argan.", 7)])
def test_the_words_are_separated_by_any_space(text: str, expected: int) -> None:
    assert count_words(text) == expected


@pytest.mark.parametrize(
    ("length", "expected"),
    [(0, 800), (6_000, 820), (120_000, 1200), (600_000, 2800), (1_000_000, 3000), (2**31 - 1, 3000), (-5, 800)],
)
def test_the_budget_grows_with_the_book_between_the_minimum_and_the_maximum(length: int, expected: int) -> None:
    assert story_words(length, AnalysisOptions()) == expected


def test_the_limits_are_those_of_the_options() -> None:
    options = AnalysisOptions(min_story_words=100, max_story_words=150)

    assert (story_words(0, options), story_words(2**31 - 1, options)) == (100, 150)

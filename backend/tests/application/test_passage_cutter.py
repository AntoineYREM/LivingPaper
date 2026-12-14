"""Cutting the text of a book into the passages that are searched and given to a character (docs/specs/rag.md, section 4;
PassageCutterTests in .NET)."""

import itertools
import random

import pytest

from livingpaper.application.passage_cutter import MAX_LENGTH, MAX_REPEATED_LENGTH, cut_passages
from livingpaper.application.passages import Passage
from livingpaper.domain.limits import text_length


def sentence(number: int) -> str:
    """100 characters with the space or the line break that follows."""
    return f"Sentence {number:04d} tells how Emma crossed the quiet garden and looked at the sky above the town."


def sentences(first: int, count: int, separator: str = " ") -> str:
    return separator.join(sentence(number) for number in range(first, first + count))


def epub(*parts: str) -> list[Passage]:
    return cut_passages(parts, lines_are_paragraphs=True)


def pdf(*parts: str) -> list[Passage]:
    return cut_passages(parts, lines_are_paragraphs=False)


def without_spaces(texts: list[str]) -> str:
    return "".join(letter for letter in "".join(texts) if not letter.isspace())


def keeps_every_rule_of_size(passages: list[Passage]) -> None:
    assert all(text_length(passage.text) <= MAX_LENGTH for passage in passages)
    assert all(text_length(passage.repeated) <= MAX_REPEATED_LENGTH for passage in passages)
    assert all(passage.body for passage in passages)


@pytest.mark.parametrize("text", ["", "   \n \n  "])
def test_no_text_gives_no_passage(text: str) -> None:
    assert epub(text) == pdf(text) == cut_passages([], lines_are_paragraphs=True) == []


def test_a_short_text_is_one_passage_with_nothing_repeated() -> None:
    [passage] = epub("  Emma opened the window.\nThe town was asleep.  ")

    assert (passage.number, passage.part, passage.repeated) == (1, 0, "")
    assert passage.body == passage.text == "Emma opened the window.\nThe town was asleep."


def test_a_long_text_is_cut_between_paragraphs_near_the_target_length() -> None:
    paragraphs = [sentences(index * 4, 4) for index in range(12)]

    passages = epub("\n".join(paragraphs))

    keeps_every_rule_of_size(passages)
    assert len(passages) > 2
    assert all(line in paragraphs for passage in passages for line in passage.body.split("\n"))
    assert all(1100 <= len(passage.text) <= 1900 for passage in passages[:-1])


def test_a_very_long_paragraph_is_cut_between_sentences() -> None:
    passages = epub(sentences(0, 80))

    keeps_every_rule_of_size(passages)
    assert len(passages) > 3
    assert all(passage.body.startswith("Sentence ") and passage.body.endswith("town.") for passage in passages)


def test_a_pdf_is_cut_between_sentences_not_where_a_page_ends() -> None:
    words = sentences(0, 60).split(" ")
    text = " ".join(word + "\n" if index % 7 == 6 else word for index, word in enumerate(words))

    passages = pdf(text)

    keeps_every_rule_of_size(passages)
    assert all(passage.body.endswith("town.") and "\n" not in passage.text for passage in passages)


def test_a_page_break_of_a_pdf_is_no_paragraph() -> None:
    assert "\f" not in "".join(passage.text for passage in pdf(sentences(0, 30, "\f")))


def test_a_text_with_no_punctuation_is_cut_between_words() -> None:
    words = [f"word{number:04d}" for number in range(1200)]

    passages = epub(" ".join(words))

    keeps_every_rule_of_size(passages)
    assert [word for passage in passages for word in passage.body.split()] == words


def test_a_text_with_no_space_at_all_is_cut_anywhere_within_the_limit_of_dotnet_and_never_inside_a_character() -> None:
    text = "a" + "\U00020000" * 4000  # Two UTF-16 units each, as .NET counts them.

    passages = epub(text)

    keeps_every_rule_of_size(passages)
    assert "".join(passage.body for passage in passages) == text
    assert all(passage.text.encode("utf-8").decode("utf-8") == passage.text for passage in passages)


def test_chinese_and_japanese_sentences_end_at_their_own_punctuation_without_a_space() -> None:
    one = "「" + "字" * 96 + "。」"

    passages = epub(one * 60)

    keeps_every_rule_of_size(passages)
    assert all(passage.body.endswith("。」") and passage.body.startswith("「") for passage in passages)


@pytest.mark.parametrize("name", ["M. Bovary", "Mme. Homais", "Mr. Darcy", "Dr. Larivière", "J. R. R. Tolkien"])
def test_the_point_of_a_title_or_an_initial_does_not_end_a_sentence(name: str) -> None:
    one = "Then " + f"{name} spoke to {name} again and " * 8 + "left the room."

    passages = epub(" ".join([one] * 20))

    keeps_every_rule_of_size(passages)
    assert all(passage.body.startswith("Then ") and passage.body.endswith("left the room.") for passage in passages)


@pytest.mark.parametrize("ending", ["« Oui. » ", "“Yes.” ", "(He left!) ", "Vraiment ? ", "Alors… "])
def test_a_sentence_can_end_with_a_closing_quote_or_a_bracket(ending: str) -> None:
    one = "Il dit " + "encore et encore " * 12 + "puis " + ending

    passages = epub(one * 20)

    keeps_every_rule_of_size(passages)
    assert all(passage.body.startswith("Il dit ") and passage.body.endswith(ending.strip()) for passage in passages)


def test_a_question_followed_by_a_small_letter_does_not_end_the_sentence() -> None:
    one = "Il demanda " + "encore : pourquoi ? dit-il, puis " * 6 + "il se tut."

    assert all(passage.body.endswith("il se tut.") for passage in epub(" ".join([one] * 20)))


def test_each_passage_starts_again_with_the_last_sentence_of_the_previous_one() -> None:
    passages = epub(sentences(0, 60))

    assert len(passages) > 2
    for previous, following in itertools.pairwise(passages):
        assert following.repeated.startswith("Sentence ") and previous.body.endswith(following.repeated)
        assert len(following.repeated) == len(sentence(0))
        assert following.text == f"{following.repeated} {following.body}"


def test_when_the_last_sentence_is_too_long_only_its_last_words_are_repeated() -> None:
    one = "It begins " + "".join(f"and word{number:02d} " for number in range(70)) + "ends here."

    passages = epub(" ".join([one] * 12))

    keeps_every_rule_of_size(passages)
    for previous, following in itertools.pairwise(passages):
        assert MAX_REPEATED_LENGTH - 15 <= len(following.repeated) <= MAX_REPEATED_LENGTH
        assert previous.body.endswith(" " + following.repeated)


def test_passages_are_numbered_through_the_book_and_stay_inside_their_part() -> None:
    parts = [sentences(0, 40), "  ", sentences(40, 3), sentences(43, 40)]

    passages = epub(*parts)

    assert [passage.number for passage in passages] == list(range(1, len(passages) + 1))
    assert sorted({passage.part for passage in passages}) == [0, 2, 3]
    for part in (0, 2, 3):
        assert without_spaces([passage.body for passage in passages if passage.part == part]) == without_spaces([parts[part]])
    assert next(passage for passage in passages if passage.part == 2).repeated == sentence(39)


@pytest.mark.parametrize(("seed", "lines_are_paragraphs"), [(1, True), (2, True), (3, False), (4, False)])
def test_any_text_loses_nothing_keeps_the_limits_and_is_always_cut_the_same_way(seed: int, lines_are_paragraphs: bool) -> None:
    pick = random.Random(seed)  # noqa: S311 - texts to test with, not a secret.
    pieces = ["a", "word", "Emma", "M.", ".", "!", "?", "…", " ", " ", " ", " ", "\n", "»", "«", '"', "。", "字", "\U0001f600"]
    long_piece = "x" * 900
    parts = ["".join(long_piece if pick.randrange(200) == 0 else pick.choice(pieces) for _ in range(3000)) for _ in range(4)]

    passages = cut_passages(parts, lines_are_paragraphs)

    keeps_every_rule_of_size(passages)
    assert without_spaces([passage.body for passage in passages]) == without_spaces(parts)
    assert cut_passages(parts, lines_are_paragraphs) == passages

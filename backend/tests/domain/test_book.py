from datetime import UTC, datetime

import pytest

from livingpaper.domain.book import Book, BookId, BookStatus, Character
from livingpaper.domain.limits import BookLimits, CharacterLimits, clip, text_length

SENT = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)


def a_book(**changes: object) -> Book:
    book = Book(BookId.parse("le-malade"), "Le Malade imaginaire", "malade.epub", SENT)
    for name, value in changes.items():
        setattr(book, name, value)
    return book


# ---- BookId ----


def test_new_produces_a_32_character_lowercase_hexadecimal_text() -> None:
    text = str(BookId.new())

    assert len(text) == 32
    assert all(character in "0123456789abcdef" for character in text)


def test_new_produces_different_ids() -> None:
    assert BookId.new() != BookId.new()


def test_try_parse_accepts_what_str_produced() -> None:
    book_id = BookId.new()

    assert BookId.try_parse(str(book_id)) == book_id


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Cyrano de Bergerac", "cyrano-de-bergerac"),
        ("  Le Malade imaginaire ", "le-malade-imaginaire"),
        ("Les Misérables", "les-miserables"),
        ("Alice's Adventures in Wonderland", "alice-s-adventures-in-wonderland"),
        ("Around the World in 80 Days!!!", "around-the-world-in-80-days"),
        ("日本語", "book"),
        ("", "book"),
        ("---", "book"),
        ("Œuvres 🎭 complètes", "uvres-completes"),
    ],
)
def test_from_title_writes_a_lowercase_slug(title: str, expected: str) -> None:
    assert str(BookId.from_title(title, lambda _: False)) == expected


def test_from_title_cuts_a_very_long_title_without_ending_on_a_hyphen() -> None:
    text = str(BookId.from_title(" ".join(["word"] * 100), lambda _: False))

    assert len(text) <= 60
    assert not text.endswith("-")
    assert BookId.try_parse(text) is not None


def test_from_title_adds_a_number_when_the_slug_is_taken() -> None:
    taken = {"cyrano", "cyrano-2"}

    assert str(BookId.from_title("Cyrano", taken.__contains__)) == "cyrano-3"


def test_from_title_keeps_the_numbered_id_valid_when_the_title_is_long() -> None:
    taken = {"a" * 60}

    text = str(BookId.from_title("a" * 200, taken.__contains__))

    assert text.endswith("-2")
    assert BookId.try_parse(text) is not None


@pytest.mark.parametrize("text", ["cyrano-de-bergerac", "a", "1984", "0123456789abcdef0123456789abcdef"])
def test_try_parse_accepts_a_slug_and_an_old_identifier(text: str) -> None:
    assert BookId.try_parse(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "   ",
        "../../etc/passwd",
        "..\\secret",
        "a/b",
        "-cyrano",
        "cyrano-",
        "cyrano--de-bergerac",
        "cyrano_de_bergerac",
        "Cyrano",
        "cyrano.json",
        "cyrano.steps",
        "cyrano de bergerac",
        "accentué",
        "00000000000000000000000000000000",
        "a" * 81,
    ],
)
def test_try_parse_rejects_anything_that_could_not_be_a_file_name_of_ours(text: str | None) -> None:
    assert BookId.try_parse(text) is None


def test_an_id_of_80_characters_is_accepted() -> None:
    assert BookId.try_parse("a" * 80) is not None


def test_parse_raises_for_what_try_parse_refuses() -> None:
    with pytest.raises(ValueError, match="identifier"):
        BookId.parse("../x")


def test_is_old_identifier_is_true_only_for_a_generated_hexadecimal_id() -> None:
    assert BookId.new().is_old_identifier
    assert not BookId.from_title("Cyrano", lambda _: False).is_old_identifier


# ---- Book ----


def test_a_new_book_is_waiting_with_nothing_analyzed_yet() -> None:
    book = a_book()

    assert book.status is BookStatus.WAITING
    assert book.updated_at == SENT
    assert book.characters == []
    assert book.summary is None
    assert (book.parts_done, book.input_tokens, book.started_at) == (0, 0, None)


def test_a_well_formed_book_has_no_limit_violation() -> None:
    book = a_book(summary="France, 1673.")
    book.characters.append(Character(1, "Argan", "The imaginary invalid.", "I am Argan."))

    assert book.find_limit_violations() == []


def test_every_too_long_field_is_reported_by_its_name_in_the_file() -> None:
    book = a_book(
        title="t" * (BookLimits.TITLE + 1),
        summary="s" * (CharacterLimits.SUMMARY + 1),
        story_summary="s" * (CharacterLimits.STORY_SUMMARY + 1),
        plot_summary="p" * (CharacterLimits.PLOT_SUMMARY + 1),
        model="m" * (BookLimits.MODEL_NAME + 1),
    )
    book.characters.append(Character(1, "n" * (CharacterLimits.NAME + 1), "d", "p" * (CharacterLimits.CHAT_PROFILE + 1)))

    assert book.find_limit_violations() == [
        "title",
        "summary",
        "storySummary",
        "plotSummary",
        "model",
        "characters[0].name",
        "characters[0].chatProfile",
    ]


def test_too_many_characters_are_reported() -> None:
    book = a_book()
    book.characters.extend(Character(index, f"C{index}", "d", "p") for index in range(1, BookLimits.MAX_CHARACTERS + 2))

    assert "characters" in book.find_limit_violations()


def test_texts_of_exactly_the_maximum_length_are_accepted() -> None:
    book = a_book(title="t" * BookLimits.TITLE, summary="s" * CharacterLimits.SUMMARY)

    assert book.find_limit_violations() == []


def test_lengths_are_counted_as_dotnet_counts_them() -> None:
    # A character outside the basic plane (an emoji) counts twice, as in .NET: a file accepted by one version is accepted by the other.
    assert text_length("a🎭") == 3
    assert a_book(title="🎭" * (BookLimits.TITLE // 2)).find_limit_violations() == []
    assert a_book(title="🎭" * (BookLimits.TITLE // 2) + "a").find_limit_violations() == ["title"]


# ---- clip ----


def test_clip_returns_the_text_unchanged_when_it_fits() -> None:
    assert clip("short text", 100) == "short text"


def test_clip_returns_the_text_unchanged_when_it_has_exactly_the_maximum_length() -> None:
    assert clip("abcde", 5) == "abcde"


def test_clip_cuts_after_the_last_whole_word_that_fits() -> None:
    assert clip("one two three four", 12) == "one two"


def test_clip_cuts_inside_the_word_when_there_is_no_space_to_cut_at() -> None:
    assert clip("abcdefghij", 4) == "abcd"


def test_clip_returns_an_empty_text_when_the_text_is_empty() -> None:
    assert clip("", 10) == ""


@pytest.mark.parametrize("text", ["a b c d e f g h i j k", "word " * 50, "🎭" * 30, "x" * 100])
def test_clip_never_returns_more_than_the_maximum(text: str) -> None:
    assert text_length(clip(text, 17)) <= 17

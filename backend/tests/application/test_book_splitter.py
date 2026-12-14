import pytest

from livingpaper.application.book_splitter import split_book, strip_boilerplate

HEADER = "The Project Gutenberg eBook of Alice's Adventures in Wonderland\nThis eBook is for the use of anyone anywhere."
START = "*** START OF THE PROJECT GUTENBERG EBOOK ALICE'S ADVENTURES IN WONDERLAND ***"
END = "*** END OF THE PROJECT GUTENBERG EBOOK ALICE'S ADVENTURES IN WONDERLAND ***"
BOOK = "Alice was beginning to get very tired.\nShe followed the White Rabbit."
LICENSE = "Project Gutenberg Literary Archive Foundation. Donations are accepted."


def test_a_pdf_is_cut_every_n_real_pages_and_empty_pages_make_no_part() -> None:
    parts = split_book("\f".join(f"page {n}" for n in range(1, 8)), 3, 2000)

    assert len(parts) == 3 and parts[0] == "page 1\npage 2\npage 3" and parts[2] == "page 7"
    assert split_book("page 1\fpage 2\f\f\f", 2, 2000) == ["page 1\npage 2"]
    assert len(split_book("a\fb\fc", 0, 0)) == 3


def test_an_epub_is_cut_every_n_pages_of_letters_at_a_line_break_and_loses_nothing() -> None:
    text = "\n".join(f"Line {n} of the book, with a few words in it." for n in range(200))

    parts = split_book(text, 2, 1000)

    assert len(parts) >= 2 and all(part.endswith("\n") for part in parts[:-1])
    assert "".join(parts) == text


@pytest.mark.parametrize("text", ["", "   ", "\f\f"])
def test_nothing_to_read_gives_no_part_and_a_small_book_is_one(text: str) -> None:
    assert split_book(text, 40, 2000) == []
    assert split_book("A short book.", 40, 2000) == ["A short book."]


def test_the_pages_around_a_gutenberg_book_are_left_out() -> None:
    assert strip_boilerplate(f"{HEADER}\n{START}\n{BOOK}\n{END}\n{LICENSE}").strip() == BOOK
    assert strip_boilerplate(f"{BOOK}\n{END}\n{LICENSE}").strip() == BOOK
    assert strip_boilerplate(f"{HEADER}\n{START}\n{BOOK}").strip() == BOOK
    assert strip_boilerplate(f"Header says: {END}\n{START}\n{BOOK}\n{END}\n{LICENSE}").strip() == BOOK
    assert strip_boilerplate(f"{START}\nPage one.\fPage two.\n{END}") == "\nPage one.\fPage two.\n"


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("*** START OF THIS PROJECT GUTENBERG EBOOK ALICE ***", "*** END OF THIS PROJECT GUTENBERG EBOOK ALICE ***"),
        ("***START OF THE PROJECT GUTENBERG EBOOK ALICE***", "***END OF THE PROJECT GUTENBERG EBOOK ALICE***"),
        ("*** start of the project gutenberg ebook alice ***", "*** end of the project gutenberg ebook alice ***"),
    ],
)
def test_the_markers_are_recognized_whatever_their_wording_or_case(start: str, end: str) -> None:
    assert strip_boilerplate(f"{HEADER}\n{start}\n{BOOK}\n{end}\n{LICENSE}").strip() == BOOK


def test_a_text_without_markers_or_with_markers_around_nothing_is_kept_whole() -> None:
    assert strip_boilerplate(BOOK) == BOOK and strip_boilerplate("") == ""
    nothing = f"{HEADER}\n{START}\n \n{END}\n{LICENSE}"
    assert strip_boilerplate(nothing) == nothing

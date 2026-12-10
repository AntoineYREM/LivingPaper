"""Reading EPUB and PDF files (the .NET BookTextExtractorTests)."""

import pytest

from livingpaper.application.book_text import BookReadError, BookRejection
from livingpaper.infrastructure.book_text_extractor import FileBookTextExtractor, html_to_text
from tests import test_books

extractor = FileBookTextExtractor()


def refused(content: bytes, reader: FileBookTextExtractor = extractor) -> BookRejection:
    with pytest.raises(BookReadError) as raised:
        reader.extract(content)
    return raised.value.rejection


def test_an_epub_gives_its_text_in_reading_order_with_its_title_and_without_tags_or_styles() -> None:
    book = extractor.extract(test_books.epub())

    assert book.title == "The Lighthouse"
    assert book.text == "Chapter one: Lina arrives at the lighthouse.\nChapter two : Marc is waiting.\nThe end."
    assert "color" not in book.text and "ignore" not in book.text


def test_an_epub_with_no_title_gives_none_so_the_file_name_is_used() -> None:
    assert extractor.extract(test_books.epub(None)).title is None


def test_epubs_that_cannot_be_read_are_refused() -> None:
    assert refused(test_books.epub("Album", '<img src="a.jpg"/>', "<div></div>")) == BookRejection.NO_TEXT
    assert refused(test_books.plain_zip()) == BookRejection.DAMAGED_EPUB
    assert refused(b"PK\x03\x04" + b"x" * 500) == BookRejection.DAMAGED_EPUB
    # An external entity is never read from the disk or the network: a document type is refused outright.
    assert refused(test_books.epub_with_external_entity()) == BookRejection.DAMAGED_EPUB


def test_a_zip_bomb_is_refused_and_an_epub_just_under_the_limit_is_read() -> None:
    small = FileBookTextExtractor(max_unpacked_bytes=1024 * 1024)
    bomb = test_books.epub_unpacking_to(2 * 1024 * 1024)

    assert len(bomb) < 20_000
    assert refused(bomb, small) == BookRejection.DAMAGED_EPUB
    assert len(small.extract(test_books.epub_unpacking_to(500 * 1024)).text) == 500 * 1024


def test_the_pages_of_a_pdf_are_read_separated_by_a_form_feed_with_its_title() -> None:
    book = extractor.extract(test_books.pdf(test_books.TEXT_PAGE, test_books.TEXT_PAGE, title="A Day at Sea"))

    assert book.text.startswith("Lina climbs the steps of the lighthouse every evening.")
    # A line of the page ends in the middle of "the": two lines are two words, as PdfPig reads them.
    assert [page for page in book.text.split("\f") if page] == [test_books.TEXT_PAGE.replace(", the boats", ", t he boats")] * 2
    assert book.title == "A Day at Sea"
    assert extractor.extract(test_books.pdf(test_books.TEXT_PAGE)).title is None


def test_a_scanned_or_broken_pdf_is_refused() -> None:
    assert refused(test_books.pdf("", "", "Page 3", "")) == BookRejection.SCANNED_PDF
    assert refused(b"%PDF-1.7\nthis is not really a PDF") == BookRejection.DAMAGED_PDF


@pytest.mark.parametrize(
    "content", [b"Just a text file.", b"%PDX-1.7 almost a PDF", b"<html><body>A web page</body></html>", b"", b"PK is my band"]
)
def test_a_file_that_is_neither_an_epub_nor_a_pdf_is_refused_whatever_its_name(content: bytes) -> None:
    assert refused(content) == BookRejection.UNSUPPORTED


def test_the_error_holds_nothing_from_the_file() -> None:
    with pytest.raises(BookReadError) as raised:
        extractor.extract(test_books.epub("T", '<img src="a.jpg"/>'))

    assert "a.jpg" not in str(raised.value)


def test_html_becomes_text_with_entities_decoded_and_scripts_dropped() -> None:
    assert (
        html_to_text("<script>alert(1)</script><h1>Title</h1><p>It&rsquo;s&nbsp;a   hot summer</p>") == "Title\nIt’s a hot summer"
    )


@pytest.mark.parametrize("line_break", ["\n", "\r\n", "\r"])
def test_a_line_break_of_the_file_is_a_space(line_break: str) -> None:
    page = line_break.join(
        [
            "<p>Elle aurait voulu savoir leurs existences, y",
            "p&eacute;n&eacute;trer,",
            "<em>s&rsquo;y</em>",
            "confondre.</p>",
            "<p>Mais elle grelottait.</p>",
        ]
    )

    assert html_to_text(page) == "Elle aurait voulu savoir leurs existences, y pénétrer, s’y confondre.\nMais elle grelottait."


@pytest.mark.parametrize(
    "page",
    [
        "one<br/>two",
        'one<br class="verse" />two',
        "one<hr/>two",
        'one<p class="x">two</p>',
        "<div>one</div><div>two</div>",
        "<ul><li>one</li><li>two</li></ul>",
        "<dl><dt>one</dt><dd>two</dd></dl>",
        "<table><tr><td>one</td></tr><tr><td>two</td></tr></table>",
        "<h2>one</h2>two",
        "<blockquote>one</blockquote><article>two</article>",
        "<P>one</P><P>two</P>",
    ],
)
def test_a_new_line_starts_at_a_break_or_at_the_edges_of_a_block(page: str) -> None:
    assert html_to_text(page) == "one\ntwo"


def test_preformatted_text_keeps_its_lines_and_inline_tags_are_no_blocks() -> None:
    page = '<p>Before\nthe verse</p><pre class="poem">First line\nsecond line</pre><p>After\nit</p>'

    assert html_to_text(page) == "Before the verse\nFirst line\nsecond line\nAfter it"
    assert html_to_text("<p>a <span>b</span> <link/> <pb/> <b>c</b></p>") == "a b c"

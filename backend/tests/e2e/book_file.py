"""A small EPUB made for the tests, with an original text (nothing is under copyright). Two chapters, long enough to be read.
The same book as the .NET end-to-end tests."""

import io
import zipfile

TITLE = "The Lighthouse Letters"
FILE_NAME = "lighthouse-letters.epub"


def build() -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as epub:
        # The first entry is "mimetype", stored without compression: that is what makes a file an EPUB.
        epub.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        epub.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        epub.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:identifier id="id">urn:uuid:5b0f6f4e-0000-4000-8000-000000000001</dc:identifier>'
            f"<dc:title>{TITLE}</dc:title><dc:language>en</dc:language></metadata>"
            '<manifest><item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="c2" href="chapter2.xhtml" media-type="application/xhtml+xml"/></manifest>'
            '<spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>',
        )
        epub.writestr("OEBPS/chapter1.xhtml", _chapter("The island", _paragraphs(1)))
        epub.writestr("OEBPS/chapter2.xhtml", _chapter("The letters", _paragraphs(2)))
    return stream.getvalue()


def _chapter(title: str, body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml">'
        f"<head><title>{title}</title></head><body><h1>{title}</h1>{body}</body></html>"
    )


def _paragraphs(chapter: int) -> str:
    text = []
    for i in range(1, 13):
        if chapter == 1:
            line = (
                f"Marguerite Voss climbed the stairs of the lighthouse for the {i}th time that evening, her lamp swinging against "
                "the cold wall. She did not like the sea, and the sea did not care. At the top she trimmed the wick, wrote the "
                "weather in her book, and thought of her brother far away."
            )
        else:
            line = (
                f"On Sunday number {i}, Captain Alder rowed to the island with a bundle of letters under his coat. He talked of "
                "old storms and old ships while Marguerite poured the tea, and she answered in short sentences, and neither of "
                "them said how much the visit mattered."
            )
        text.append(f"<p>{line}</p>")
    return "".join(text)

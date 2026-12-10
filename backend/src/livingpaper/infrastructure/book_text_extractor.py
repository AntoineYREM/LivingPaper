"""Reads the text of an EPUB or a PDF (BookTextExtractor in .NET). The kind of file is recognised from its first bytes, never from
its name: a text file renamed ".pdf" is not taken for a PDF.
- EPUB: a zip of XHTML pages. content.opf lists them in reading order (the "spine").
- PDF: pdfminer.six gives the letters of each page with their place; they are put back into words in the order PdfPig, the
  library of the .NET version, gives them, so that both versions read the same text. A scanned PDF has pictures of pages and
  almost no text: refused.
Nothing of the file (text, title, names inside the zip) is put in an error or a log."""

import html
import io
import re
import zipfile
from collections.abc import Iterator
from typing import Any
from urllib.parse import unquote
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from pdfminer.converter import PDFPageAggregator
from pdfminer.layout import LTChar, LTComponent, LTPage
from pdfminer.pdfdocument import PDFDocument
from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
from pdfminer.pdfpage import PDFPage
from pdfminer.pdfparser import PDFParser
from pdfminer.utils import decode_text

from livingpaper.application.book_text import BookReadError, BookRejection, BookText

# A zip can hold a small file that becomes huge once unpacked (a "zip bomb"). The text of a novel is a few MB.
DEFAULT_MAX_UNPACKED_BYTES = 100 * 1024 * 1024
# Below this many letters per page, a PDF is a scanned book: a real page of text has well over 100.
MIN_LETTERS_PER_PDF_PAGE = 100
# container.xml and content.opf are small; a bigger one is not a book.
MAX_XML_BYTES = 5 * 1024 * 1024
_CHUNK = 81920


class FileBookTextExtractor:
    def __init__(self, max_unpacked_bytes: int = DEFAULT_MAX_UNPACKED_BYTES) -> None:
        self.max_unpacked_bytes = max_unpacked_bytes

    def extract(self, content: bytes) -> BookText:
        # A zip file starts with "PK" and the bytes 3 and 4, a PDF with "%PDF-".
        if content[:4] == b"PK\x03\x04":
            return self._read_epub(content)
        if content[:5] == b"%PDF-":
            return _read_pdf(content)
        raise BookReadError(BookRejection.UNSUPPORTED)

    def _read_epub(self, content: bytes) -> BookText:
        # Counts the bytes really unpacked, not the size the zip announces: an announced size can be forged.
        budget = [self.max_unpacked_bytes]
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                # META-INF/container.xml says where the package file (content.opf) is.
                container = _load_xml(archive, "META-INF/container.xml", budget)
                rootfile = next((element for element in container.iter() if _local(element.tag) == "rootfile"), None)
                opf_path = rootfile.get("full-path") if rootfile is not None else None
                if opf_path is None:
                    raise BookReadError(BookRejection.DAMAGED_EPUB)
                opf = _load_xml(archive, opf_path, budget)
                opf_folder = opf_path[: opf_path.rfind("/") + 1]

                # The manifest lists every file with an id; the spine gives the reading order as a list of ids.
                files: dict[str, str] = {}
                for element in opf.iter():
                    item_id, href = element.get("id"), element.get("href")
                    if _local(element.tag) == "item" and item_id is not None and href is not None:
                        files.setdefault(item_id, href)
                order = [
                    _resolve_path(opf_folder, files[ref])
                    for element in opf.iter()
                    if _local(element.tag) == "itemref" and (ref := element.get("idref")) is not None and ref in files
                ]
                title_element = next((element for element in opf.iter() if _local(element.tag) == "title"), None)
                title = "".join(title_element.itertext()).strip() if title_element is not None else None

                text = []
                names = set(archive.namelist())
                for path in order:
                    if path not in names:
                        continue  # A missing page should not stop the whole book.
                    page = _read_bounded(archive, path, budget)
                    text.append(html_to_text(page.decode("utf-8", errors="replace")) + "\n")
                return _checked(title, "".join(text), BookRejection.NO_TEXT)
        except (
            zipfile.BadZipFile,
            ParseError,
            DefusedXmlException,
            OSError,
            NotImplementedError,
            RuntimeError,
            EOFError,
            ValueError,
        ):
            raise BookReadError(BookRejection.DAMAGED_EPUB) from None


def _local(tag: Any) -> str:
    """The name of an element without its namespace: {http://www.idpf.org/2007/opf}item -> item."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _load_xml(archive: zipfile.ZipFile, path: str, budget: list[int]) -> Element:
    """The XML of an EPUB is read with document types refused: an entity is never expanded, nothing is fetched."""
    if path not in archive.namelist():
        raise BookReadError(BookRejection.DAMAGED_EPUB)
    content = _read_bounded(archive, path, budget, MAX_XML_BYTES)
    element: Element = fromstring(content, forbid_dtd=True)
    return element


def _read_bounded(archive: zipfile.ZipFile, path: str, budget: list[int], entry_limit: int | None = None) -> bytes:
    """Unpacks an entry, stopping as soon as more bytes than the budget have come out. The budget is shared by the whole book, so
    a hundred small pages cannot add up to more than a book can hold either."""
    limit = min(budget[0], entry_limit if entry_limit is not None else budget[0])
    memory = bytearray()
    with archive.open(path) as source:
        while chunk := source.read(_CHUNK):
            if len(memory) + len(chunk) > limit:
                raise BookReadError(BookRejection.DAMAGED_EPUB)
            memory.extend(chunk)
    budget[0] -= len(memory)
    return bytes(memory)


def _resolve_path(folder: str, href: str) -> str:
    """The href in content.opf is relative to its folder and may be URL-encoded ("Chapter%201.xhtml") or go up a folder
    ("../Text/ch1.xhtml"). Zip entry names use "/" and no ".."."""
    parts: list[str] = []
    for part in (folder + unquote(href.split("#")[0].replace("+", " "))).split("/"):
        if part == "..":
            if parts:
                parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


_HEAD_OR_SCRIPT = re.compile(r"<(head|script|style)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_PRE_OR_LINE_BREAK = re.compile(r"(?P<pre><pre\b.*?</pre\s*>)|[\r\n]+", re.IGNORECASE | re.DOTALL)
# <br> and <hr>, and the opening or closing tag of a block.
_BREAK = re.compile(
    r"</?(br|hr|p|div|h[1-6]|ul|ol|li|dl|dt|dd|table|tr|blockquote|pre|section|article|header|footer|aside|nav|figure|figcaption)\b[^>]*>",
    re.IGNORECASE,
)
_TAG = re.compile(r"<[^>]*>")
_SPACES = re.compile(r"\s+")


def html_to_text(page: str) -> str:
    """Plain text from an XHTML page. Regular expressions rather than an XML parser, because real EPUB pages often use HTML entities
    such as &nbsp; that an XML parser refuses. A new line is a break of the page as it is read: <br>, or the edge of a block. A line
    break of the file itself is a space, as in a browser, except inside <pre>."""
    text = _HEAD_OR_SCRIPT.sub(" ", page)
    text = _PRE_OR_LINE_BREAK.sub(lambda match: match.group(0) if match.group("pre") else " ", text)
    text = _BREAK.sub("\n", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)
    lines = (_SPACES.sub(" ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def _read_pdf(content: bytes) -> BookText:
    try:
        parser = PDFParser(io.BytesIO(content))
        document = PDFDocument(parser)
        resources = PDFResourceManager()
        device = PDFPageAggregator(resources, laparams=None)
        interpreter = PDFPageInterpreter(resources, device)
        pages = []
        for page in PDFPage.create_pages(document):
            interpreter.process_page(page)
            layout = device.get_result()
            # Words joined by spaces: a line break inside a paragraph does not matter to the AI. Pages are separated by a form
            # feed so the analysis can cut the book by real pages.
            pages.append(" ".join(_words(layout)) + "\f")
        title = _title_of(document)
    except BookReadError:
        raise
    except Exception:
        # pdfminer raises several kinds of exception for a broken, encrypted or unusual file: all mean "cannot read it".
        raise BookReadError(BookRejection.DAMAGED_PDF) from None
    text = "".join(pages)
    letters = sum(1 for character in text if character.isalpha())
    if not pages or letters < MIN_LETTERS_PER_PDF_PAGE * len(pages):
        raise BookReadError(BookRejection.SCANNED_PDF)
    return _checked(title, text, BookRejection.SCANNED_PDF)


def _title_of(document: PDFDocument) -> str | None:
    for info in document.info:
        value = info.get("Title")
        if isinstance(value, bytes):
            return decode_text(value).strip()
        if isinstance(value, str):
            return value.strip()
    return None


_UNMAPPED = re.compile(r"\(cid:(\d+)\)")


def _letters(component: Any) -> Iterator[LTChar]:
    for child in component:
        if isinstance(child, LTChar):
            yield child
        elif isinstance(child, LTComponent) and hasattr(child, "__iter__"):
            yield from _letters(child)


def _words(page: LTPage) -> list[str]:
    """The words of a page as PdfPig gives them: the letters from the top of the page to the bottom, then from left to right, a
    word ending at a space, at a change of line, or at a gap between two letters (a fifth of the size of the letters)."""
    letters = []
    for letter in _letters(page):
        text = letter.get_text()
        # A code that has no letter in the font is the code itself, as PdfPig reads it (a tab, most often).
        unmapped = _UNMAPPED.fullmatch(text)
        x, y = letter.matrix[4], letter.matrix[5]
        letters.append((y, x, chr(int(unmapped.group(1))) if unmapped else text, letter.adv, letter.size))
    letters.sort(key=lambda item: (-item[0], item[1]))
    words: list[str] = []
    word = ""
    last: tuple[float, float, float] | None = None
    for y, x, text, advance, size in letters:
        if text.isspace():
            if word:
                words.append(word)
            word, last = "", None
            continue
        if last is not None:
            last_y, last_end, last_size = last
            if y != last_y or x < last_end - 1 or x - last_end > 0.2 * max(size, last_size):
                if word:
                    words.append(word)
                word = ""
        word += text
        last = (y, x + advance, size)
    if word:
        words.append(word)
    return words


def _checked(title: str | None, text: str, empty_rejection: BookRejection) -> BookText:
    cleaned = text.strip()
    if not any(character.isalpha() for character in cleaned):
        raise BookReadError(empty_rejection)
    return BookText(title if title and title.strip() else None, cleaned)

"""Preparing the text of a book for the analysis (BookSplitter and BookBoilerplate in .NET)."""

import re
from itertools import batched

_START = re.compile(r"\*{3}\s*START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\r\n]*?\*{3}", re.IGNORECASE)
_END = re.compile(r"\*{3}\s*END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK[^\r\n]*?\*{3}", re.IGNORECASE)


def strip_boilerplate(text: str) -> str:
    """A book of Project Gutenberg is wrapped in pages that are not the book (a header, the license, a request for donations):
    what is outside of the markers "*** START OF THE PROJECT GUTENBERG EBOOK ... ***" and "*** END OF ..." is left out. A text
    without them is untouched, and so is one whose markers would leave nothing."""
    start = _START.search(text)
    begin = start.end() if start else 0
    end = _END.search(text, begin)
    book = text[begin : end.start() if end else len(text)]
    return text if not book.strip() else book


def split_book(text: str, pages_per_part: int, characters_per_page: int) -> list[str]:
    """The parts the model reads one at a time. A PDF (pages separated by a form feed) is cut every pages_per_part real pages. An
    EPUB has no pages: it is cut every pages_per_part x characters_per_page characters, at a line break when one is close, so a
    sentence is rarely cut in two."""
    pages_per_part = max(1, pages_per_part)
    characters_per_page = max(1, characters_per_page)
    if "\f" in text:
        parts = ["\n".join(page for page in pages if _trim(page)) for pages in batched(text.split("\f"), pages_per_part)]
    else:
        parts = _split_by_length(text, pages_per_part * characters_per_page)
    return [part for part in parts if _trim(part)]


def _split_by_length(text: str, length: int) -> list[str]:
    size = min(length, (2**31 - 1) // 2)
    parts, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # Look back for a line break, but not further than a tenth of the part.
            line_break = text.rfind("\n", start, end)
            if line_break > start + (size * 9 // 10):
                end = line_break + 1
        parts.append(text[start:end])
        start = end
    return parts


def _trim(text: str) -> str:
    """.NET's Trim() removes the white space of Unicode, as str.strip() does."""
    return text.strip()

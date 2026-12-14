"""Helpers for the tests of the pages: a client with books in its library, and a look at the HTML."""

import re
from html.parser import HTMLParser

from fastapi import FastAPI

from livingpaper.domain.book import Book


def add_books(app: FastAPI, *books: Book) -> None:
    for book in books:
        app.state.library.books.save(book)


def text_of(html: str) -> str:
    """The visible text of a page, with its spaces folded: what a reader sees."""

    class Collector(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.parts: list[str] = []
            self.skip = 0

        def handle_starttag(self, tag: str, attrs: object) -> None:
            if tag in {"script", "style", "title"}:
                self.skip += 1

        def handle_endtag(self, tag: str) -> None:
            if tag in {"script", "style", "title"}:
                self.skip -= 1

        def handle_data(self, data: str) -> None:
            if not self.skip:
                self.parts.append(data)

    collector = Collector()
    collector.feed(html)
    return re.sub(r"\s+", " ", " ".join(collector.parts)).strip()

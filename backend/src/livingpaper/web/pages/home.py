"""The home page of a visitor in platform mode: 3 featured characters, then the other offered books."""

from typing import Any

from fastapi import Request
from starlette.responses import Response

from livingpaper.domain.book import BookId
from livingpaper.web.pages.common import library_of
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import offer_of, visitor_chat_available


def visitor_home(request: Request) -> Response:
    offer = offer_of(request)
    library = library_of(request)
    featured: list[dict[str, Any]] = []
    featured_books: set[str] = set()
    for item in offer.featured():
        parsed = BookId.try_parse(item.book_id)
        found = None if parsed is None else library.find(parsed)
        if found is None:
            continue
        character = next((c for c in found.book.characters if c.position == item.position), None)
        if character is None:
            continue
        featured.append({"book": found.book, "character": character})
        featured_books.add(str(found.book.id))
    others = []
    for book_id in offer.current().public_book_ids:
        parsed = BookId.try_parse(book_id)
        found = None if parsed is None else library.find(parsed)
        if found is not None and str(found.book.id) not in featured_books:
            others.append(found.book)
    return templates_of(request).response(
        request,
        "home.html",
        {
            "featured": featured,
            "books": others,
            "chat_available": visitor_chat_available(request),
        },
    )

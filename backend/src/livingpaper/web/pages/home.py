"""The home page of a visitor in platform mode: three characters to choose from, one click from the chat, then the books."""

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
    choices: list[dict[str, Any]] = []
    for item in offer.home_characters():
        parsed = BookId.try_parse(item.book_id)
        found = None if parsed is None else library.find(parsed)
        character = None if found is None else next((c for c in found.book.characters if c.position == item.position), None)
        if found is not None and character is not None:
            choices.append({"book": found.book, "character": character})
    books = []
    for book_id in offer.current().public_book_ids:
        parsed = BookId.try_parse(book_id)
        found = None if parsed is None else library.find(parsed)
        if found is not None:
            books.append(found.book)
    context = {"choices": choices, "books": books, "chat_available": visitor_chat_available(request)}
    return templates_of(request).response(request, "home.html", context)

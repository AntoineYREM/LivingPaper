"""The home page of a visitor in platform mode: three characters to choose from, one click from the chat, then the books."""

from typing import Any

from fastapi import Request
from starlette.responses import Response

from livingpaper.domain.book import BookId
from livingpaper.web.localization.localizer import Localizer
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.common import library_of
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import offer_of, visitor_chat_available


def visitor_home(request: Request) -> Response:
    offer = offer_of(request)
    library = library_of(request)
    t = localizer_of(request)
    choices: list[dict[str, Any]] = []
    for item in offer.home_characters():
        parsed = BookId.try_parse(item.book_id)
        found = None if parsed is None else library.find(parsed)
        character = None if found is None else next((c for c in found.book.characters if c.position == item.position), None)
        if found is not None and character is not None:
            choices.append({"book": found.book, "character": character, "line": famous_line(t, item.book_id, character.name)})
    books = []
    for book_id in offer.current().public_book_ids:
        parsed = BookId.try_parse(book_id)
        found = None if parsed is None else library.find(parsed)
        if found is not None:
            books.append(found.book)
    context = {"choices": choices, "books": books, "chat_available": visitor_chat_available(request)}
    return templates_of(request).response(request, "home.html", context)


def famous_line(t: Localizer, book_id: str, name: str) -> str | None:
    """What the character says in the book, for the three shipped ones: quoted from public-domain texts (Marx-Aveling, Flaubert,
    Thomas and Guillemard, Rostand, Carroll, Bué)."""
    lines = {
        ("madame-bovary", "Emma Bovary"): t("home.line.emma"),
        ("cyrano-de-bergerac", "Cyrano de Bergerac"): t("home.line.cyrano"),
        ("alice-s-adventures-in-wonderland", "Alice"): t("home.line.alice"),
    }
    return lines.get((book_id, name))

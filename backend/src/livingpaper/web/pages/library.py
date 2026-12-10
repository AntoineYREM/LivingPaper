"""My library: the books, their status, and what can be done with each (open, retry, delete). Sending a book is the page Add; the
page of a book is book.py. The list is also served alone (?handler=List), for the page to refresh it while an analysis runs."""

from typing import Any

from fastapi import APIRouter, Request
from starlette.responses import Response

from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import forget_notice, read_notice
from livingpaper.web.pages.common import is_handler, library_of, model_choices_of, presenter_of
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/")
def library_page(request: Request, handler: str | None = None) -> Response:
    templates = templates_of(request)
    context = _load(request)
    if is_handler(handler, "List"):
        return templates.response(request, "partials/book_list.html", context)
    context["notice"] = read_notice(request, localizer_of(request))
    response = templates.response(request, "library.html", context)
    forget_notice(request, response)
    return response


def _load(request: Request) -> dict[str, Any]:
    library = library_of(request)
    presenter = presenter_of(request)
    listing = library.list()
    rows = [presenter.describe(book) for book in listing.books]
    return {
        "rows": rows,
        "unreadable": listing.unreadable,
        "has_examples": not rows and bool(library.list_examples().books),
        # The books whose export holds pieces of their text (with the passages, PAPER-123).
        "holding_passages": set(),
        "analysis_off": not model_choices_of(request).analysis_enabled(),
    }

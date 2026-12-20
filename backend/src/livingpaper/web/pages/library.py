"""My library: the books, their status, and what can be done with each (open, retry, delete). Sending a book is the page Add; the
page of a book is book.py. The list is also served alone (?handler=List), for the page to refresh it while an analysis runs."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.books import BookLookup
from livingpaper.domain.book import BookId
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import DELETED, RETRIED, forget_notice, read_notice, set_notice
from livingpaper.web.pages.common import book_service_of, is_handler, library_of, model_choices_of, presenter_of
from livingpaper.web.pages.home import visitor_home
from livingpaper.web.pages.student import student_home
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import is_student, is_teacher, is_visitor

router = APIRouter()


@router.get("/")
def library_page(request: Request, handler: str | None = None) -> Response:
    if is_teacher(request):
        return RedirectResponse("/teacher", status_code=302)
    if is_student(request):
        return student_home(request)
    if is_visitor(request):
        return visitor_home(request)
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
        # The books whose export holds pieces of their text: their passages.
        "holding_passages": {book.id for book in listing.books if library.holds_passages(BookLookup(book, is_example=False))},
        "analysis_off": not model_choices_of(request).analysis_enabled(),
    }


@router.post("/")
async def library_post(request: Request, handler: str | None = None) -> Response:
    """Delete a book, or retry its analysis."""
    retry = is_handler(handler, "Retry")
    if not retry and not is_handler(handler, "Delete"):
        raise HTTPException(status_code=400)
    form = await request.form()
    sent = form.get("id")
    book_id = BookId.try_parse(sent if isinstance(sent, str) else None)
    book = next((candidate for candidate in library_of(request).list().books if candidate.id == book_id), None)
    service = book_service_of(request)
    if book is None or not await run_in_threadpool(service.retry if retry else service.delete, book.id):
        raise HTTPException(status_code=404)
    response = RedirectResponse("/", status_code=302)
    set_notice(response, RETRIED if retry else DELETED, book.title)
    return response

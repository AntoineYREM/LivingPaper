"""The page of a book: its summary and its characters once the analysis is done, its progress (refreshed by itself) while it runs,
and what went wrong, with Retry, when it failed. An example opens here too, read only, with the way to copy it into the library.
The progress is also served alone (?handler=Progress), for the page to refresh it while the analysis runs; so are the passages of a
book done (?handler=Passages), while they are turned into vectors."""

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.settings import SettingsFileError
from livingpaper.domain.book import Book, BookStatus
from livingpaper.web.book_presenter import PassagesPanel
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import INDEXING, RETRIED, forget_notice, read_notice, set_notice
from livingpaper.web.pages.common import (
    book_service_of,
    is_handler,
    library_of,
    llm_settings_of,
    model_choices_of,
    parse_book_id,
    presenter_of,
)
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import (
    is_student,
    is_visitor,
    open_talks,
    reads_as_guest,
    refuse_hidden_book,
    student_chat_available,
    visitor_chat_available,
)

router = APIRouter()


@router.get("/books/{book_id}")
def book_page(request: Request, book_id: str, handler: str | None = None) -> Response:
    parsed = parse_book_id(book_id)
    refuse_hidden_book(request, parsed)
    found = library_of(request).find(parsed)
    if found is None:
        raise HTTPException(status_code=404)
    book = found.book
    presenter = presenter_of(request)
    templates = templates_of(request)
    is_done = book.status == BookStatus.DONE
    panel = None if is_done else presenter.progress(book, with_passages=_with_passages(request))
    passages = _passages(request, book, found.is_example)

    if is_handler(handler, "Progress"):
        panel = panel or presenter.progress(book, with_passages=_with_passages(request))
        return templates.response(request, "partials/book_progress.html", {"panel": panel})
    if is_handler(handler, "Passages"):
        if passages is None or reads_as_guest(request):
            raise HTTPException(status_code=404)
        return templates.response(request, "partials/book_passages.html", {"passages": passages})

    context = {
        "book": book,
        "row": presenter.describe(book),
        "panel": panel,
        "passages": passages,
        "is_example": found.is_example,
        "is_done": is_done,
        "characters": sorted(book.characters, key=lambda character: character.position),
        "facts": presenter.facts(book) if is_done else [],
        "talks": open_talks(request, book.id),
        "chat_available": is_done
        and (
            student_chat_available(request)
            if is_student(request)
            else visitor_chat_available(request)
            if is_visitor(request)
            else model_choices_of(request).chat_available()
        ),
        "export": None if reads_as_guest(request) else (book_service_of(request).describe_export(book.id) if is_done else None),
        "notice": read_notice(request, localizer_of(request)),
    }
    response = templates.response(request, "book.html", context)
    forget_notice(request, response)
    return response


@router.post("/books/{book_id}")
async def book_post(request: Request, book_id: str, handler: str | None = None) -> Response:
    """Retry the analysis of the book, or ask for the vectors of its passages (of an example too). An example is never analyzed."""
    parsed = parse_book_id(book_id)
    refuse_hidden_book(request, parsed)
    if reads_as_guest(request):
        raise HTTPException(status_code=404)
    service = book_service_of(request)
    if is_handler(handler, "Reindex"):
        found = library_of(request).find(parsed)
        if found is None:
            raise HTTPException(status_code=404)
        response = RedirectResponse(f"/books/{parsed}", status_code=302)
        # The state may have changed since the page was shown (two clicks, another tab): the page then just shows what it is.
        if await run_in_threadpool(service.reindex, parsed):
            set_notice(response, INDEXING, found.book.title)
        return response
    if not is_handler(handler, "Retry"):
        raise HTTPException(status_code=400)
    if not await run_in_threadpool(service.retry, parsed):
        raise HTTPException(status_code=404)
    retried = service.books.get(parsed)
    response = RedirectResponse(f"/books/{parsed}", status_code=302)
    set_notice(response, RETRIED, retried.title if retried is not None else "")
    return response


def _with_passages(request: Request) -> bool:
    """The analysis ends by keeping the passages: a model for vectorization is chosen and the index can be used here."""
    try:
        return request.app.state.passages.check() is None and llm_settings_of(request).embedding_provider() is not None
    except SettingsFileError:
        # The settings page says what is wrong with the file; this page does not repeat it.
        return False


def _passages(request: Request, book: Book, is_example: bool) -> PassagesPanel | None:
    service = book_service_of(request)
    view = service.describe_example_passages(book) if is_example else service.describe_passages(book)
    return None if view is None else presenter_of(request).passages(book, view)

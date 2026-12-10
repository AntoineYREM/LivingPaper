"""The page of a book: its summary and its characters once the analysis is done, its progress (refreshed by itself) while it runs,
and what went wrong, with Retry, when it failed. An example opens here too, read only, with the way to copy it into the library.
The progress is also served alone (?handler=Progress), for the page to refresh it while the analysis runs."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import Response

from livingpaper.domain.book import BookStatus
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import forget_notice, read_notice
from livingpaper.web.pages.common import is_handler, library_of, model_choices_of, parse_book_id, presenter_of
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/books/{book_id}")
def book_page(request: Request, book_id: str, handler: str | None = None) -> Response:
    found = library_of(request).find(parse_book_id(book_id))
    if found is None:
        raise HTTPException(status_code=404)
    book = found.book
    presenter = presenter_of(request)
    templates = templates_of(request)
    is_done = book.status == BookStatus.DONE
    # The chapter of the passages is announced once a model for vectorization can be chosen (PAPER-123).
    panel = None if is_done else presenter.progress(book, with_passages=False)

    if is_handler(handler, "Progress"):
        return templates.response(request, "partials/book_progress.html", {"panel": panel or presenter.progress(book, False)})

    context = {
        "book": book,
        "row": presenter.describe(book),
        "panel": panel,
        "is_example": found.is_example,
        "is_done": is_done,
        "characters": sorted(book.characters, key=lambda character: character.position),
        "facts": presenter.facts(book) if is_done else [],
        "chat_available": is_done and model_choices_of(request).chat_available(),
        "export_has_passages": is_done and library_of(request).holds_passages(found),
        "notice": read_notice(request, localizer_of(request)),
    }
    response = templates.response(request, "book.html", context)
    forget_notice(request, response)
    return response

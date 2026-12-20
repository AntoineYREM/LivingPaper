"""The examples: public-domain books already analyzed, shipped with the application and readable without a key (the chat needs a
model). They are read only: they open on the same page as a book of the library, without what changes a book, and the only thing
that can be done with one is to copy it into the library, where it becomes a book like any other."""

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.book_archive import ExampleRejection
from livingpaper.domain.book import BookId
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import EXAMPLE_ADDED, EXAMPLE_ADDED_WITHOUT_PASSAGES, set_notice
from livingpaper.web.pages.common import book_service_of, is_handler, library_of, presenter_of
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import is_student, is_visitor, offer_of

router = APIRouter()


@router.get("/examples")
def examples_page(request: Request) -> Response:
    if is_student(request):
        raise HTTPException(status_code=404)
    return _render(request, None)


@router.post("/examples")
async def add_example(request: Request, handler: str | None = None) -> Response:
    if not is_handler(handler, "Add"):
        raise HTTPException(status_code=400)
    form = await request.form()
    example_id = BookId.try_parse(str(form.get("id") or ""))
    if example_id is None:
        raise HTTPException(status_code=404)
    result = await run_in_threadpool(book_service_of(request).add_example, example_id)
    if result.added is not None:
        response = RedirectResponse(f"/books/{result.added.id}", status_code=302)
        set_notice(response, EXAMPLE_ADDED_WITHOUT_PASSAGES if result.passages_dropped else EXAMPLE_ADDED, result.added.title)
        return response
    if result.rejection == ExampleRejection.NOT_FOUND:
        raise HTTPException(status_code=404)
    example = library_of(request).find(example_id)
    title = example.book.title if example is not None else ""
    return _render(request, localizer_of(request)("examples.error.duplicate", title=title))


def _render(request: Request, error: str | None) -> Response:
    presenter = presenter_of(request)
    books = library_of(request).list_examples().books
    if is_visitor(request):
        offered = set(offer_of(request).current().public_book_ids)
        books = [book for book in books if str(book.id) in offered]
    rows = [presenter.describe(book) for book in books]
    return templates_of(request).response(
        request, "examples.html", {"rows": rows, "error": error, "visitor": is_visitor(request)}
    )

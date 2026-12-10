"""The examples: public-domain books already analyzed, shipped with the application and readable without a key (the chat needs a
model). They are read only: they open on the same page as a book of the library, without what changes a book. Copying one into the
library comes with the import and export (PAPER-125)."""

from fastapi import APIRouter, Request
from starlette.responses import Response

from livingpaper.web.pages.common import library_of, presenter_of
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/examples")
def examples_page(request: Request) -> Response:
    presenter = presenter_of(request)
    rows = [presenter.describe(book) for book in library_of(request).list_examples().books]
    return templates_of(request).response(request, "examples.html", {"rows": rows, "error": None})

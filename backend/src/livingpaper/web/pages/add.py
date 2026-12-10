"""Sending a book (Add.cshtml in .NET). A book that is accepted takes the user to its page, where the analysis shows its progress and
then the characters. The file and the text of a book never go in a log. The size of the request is checked before it is read
(upload_limit.py)."""

from typing import Any

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.responses import RedirectResponse, Response

from livingpaper.application.book_service import MAX_BOOK_BYTES
from livingpaper.application.book_text import AddBookResult, BookRejection
from livingpaper.application.settings import SettingsFileError
from livingpaper.application.settings_service import ModelSummary
from livingpaper.web.localization.localizer import Localizer
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import ADDED, REPLACED, set_notice
from livingpaper.web.pages.common import book_service_of, llm_settings_of
from livingpaper.web.templating import templates_of
from livingpaper.web.upload_limit import TOO_LARGE

router = APIRouter()

# The request may be a little larger than the largest book: the form carries other fields too.
MAX_REQUEST_BYTES = MAX_BOOK_BYTES + 5 * 1024 * 1024
MAX_MEGABYTES = MAX_BOOK_BYTES // (1024 * 1024)

_ERRORS = {
    BookRejection.EMPTY: "books.error.empty",
    BookRejection.UNSUPPORTED: "books.error.unsupported",
    BookRejection.SCANNED_PDF: "books.error.scannedPdf",
    BookRejection.DAMAGED_EPUB: "books.error.damagedEpub",
    BookRejection.DAMAGED_PDF: "books.error.damagedPdf",
    BookRejection.NO_TEXT: "books.error.noText",
    BookRejection.DUPLICATE: "books.error.duplicate",
}


@router.get("/add")
def add_page(request: Request, refused: str | None = None) -> Response:
    t = localizer_of(request)
    file_error = _describe(t, BookRejection.TOO_LARGE) if refused == TOO_LARGE else None
    return _render(request, file_error=file_error)


@router.post("/add")
async def add_book(request: Request) -> Response:
    form = await request.form()
    try:
        file, title = form.get("file"), form.get("title")
        typed_title = title if isinstance(title, str) else None
        replace = str(form.get("replace") or "").lower() == "true"
        # At most one byte more than a book may hold: enough to know it is too large.
        content = await file.read(MAX_BOOK_BYTES + 1) if isinstance(file, UploadFile) else None
        file_name = file.filename if isinstance(file, UploadFile) else None
    finally:
        # The file sent waits in a temporary file: it is removed at once.
        await form.close()
    if content is not None:
        result = await run_in_threadpool(book_service_of(request).add, content, file_name, typed_title, replace)
    else:
        result = AddBookResult(None, BookRejection.EMPTY)
    if result.added is not None:
        response = RedirectResponse(f"/books/{result.added.id}", status_code=302)
        set_notice(response, REPLACED if result.replaced else ADDED, result.added.title)
        return response
    rejection = result.rejection or BookRejection.UNSUPPORTED
    return _render(request, file_error=_describe(localizer_of(request), rejection), typed_title=typed_title, replace=replace)


def _render(request: Request, file_error: str | None = None, typed_title: str | None = None, replace: bool = False) -> Response:
    t = localizer_of(request)
    context: dict[str, Any] = {
        "max_megabytes": MAX_MEGABYTES,
        "file_error": file_error,
        "typed_title": typed_title,
        "replace": replace,
        "analysis_off": True,
        "analysis_model": None,
        "vectorization_model": None,
        "analysis_around": t("books.add.before.analysis").split("{model}", 1),
    }
    try:
        view = llm_settings_of(request).get()
    except SettingsFileError:
        # The settings page says what is wrong with the file; this page does not repeat it.
        view = None
    if view is not None and view.is_analysis_enabled:
        context["analysis_off"] = False
        context["analysis_model"] = next(_named(model) for model in view.models if model.id == view.analysis_model_id)
    if view is not None:
        # The passages are kept when a model for vectorization is chosen and its key can be read, and the index can be used.
        vectorization = next(
            (model for model in view.models if model.id == view.embedding_model_id and not model.key_unreadable), None
        )
        if vectorization is not None and request.app.state.passages.check() is None:
            context["vectorization_model"] = _named(vectorization)
    return templates_of(request).response(request, "add.html", context)


def _named(model: ModelSummary) -> str:
    return f"{model.display_name} ({model.name})"


def _describe(t: Localizer, rejection: BookRejection) -> str:
    if rejection == BookRejection.TOO_LARGE:
        message = t("books.error.tooLarge", max=MAX_MEGABYTES)
    else:
        message = t(_ERRORS.get(rejection, "books.error.unsupported"))
    return t("books.error.prefix", message=message)

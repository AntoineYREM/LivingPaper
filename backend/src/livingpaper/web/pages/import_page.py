"""Importing an analyzed book from the file of an export (Import.cshtml in .NET), and downloading that file (ExportEndpoint). The
file sent is untrusted: the service reads at most 30 MB (a book with its passages) and validates it before keeping anything. A book
of the library with the same address or title is replaced only when the user ticks "Replace" and sends the file again. A book that is
accepted takes the user to its page. The size of the request is checked before it is read (upload_limit.py)."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.responses import RedirectResponse, Response

from livingpaper.application.book_archive import MAX_IMPORT_BYTES, ImportBookResult, ImportRejection
from livingpaper.web.localization.localizer import Localizer
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import IMPORTED, IMPORTED_REPLACED, IMPORTED_WITHOUT_PASSAGES, set_notice
from livingpaper.web.pages.common import book_service_of, parse_book_id
from livingpaper.web.templating import templates_of
from livingpaper.web.upload_limit import TOO_LARGE

router = APIRouter()

# The request may be a little larger than the largest file: the form carries other fields too.
MAX_REQUEST_BYTES = MAX_IMPORT_BYTES + 1024 * 1024
MAX_MEGABYTES = MAX_IMPORT_BYTES // (1024 * 1024)

_ERRORS = {
    ImportRejection.EMPTY: "import.error.empty",
    ImportRejection.NOT_JSON: "import.error.notJson",
    ImportRejection.UNKNOWN_VERSION: "import.error.unknownVersion",
    ImportRejection.NEWER_VERSION: "import.error.newerVersion",
    ImportRejection.NOT_ANALYZED: "import.error.notAnalyzed",
    ImportRejection.CONFLICT: "import.error.conflict",
}


@router.get("/books/{book_id}/export")
async def export_book(request: Request, book_id: str) -> Response:
    """An attachment, whatever the browser would like to do with JSON, never taken for a page. A GET changes nothing: no token."""
    exported = await run_in_threadpool(book_service_of(request).export, parse_book_id(book_id))
    if exported is None:
        raise HTTPException(status_code=404)
    headers = {
        "Content-Disposition": f'attachment; filename="{exported.file_name}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    return Response(exported.content, media_type="application/json", headers=headers)


@router.get("/import")
def import_page(request: Request, refused: str | None = None) -> Response:
    """refused: set when a file was too large to be read at all."""
    file_error = _describe(localizer_of(request), ImportRejection.TOO_LARGE, None) if refused == TOO_LARGE else None
    return _render(request, file_error=file_error)


@router.post("/import")
async def import_book(request: Request) -> Response:
    form = await request.form()
    try:
        file = form.get("file")
        replace = str(form.get("replace") or "").lower() == "true"
        # At most one byte more than a file may hold: enough to know it is too large.
        content = await file.read(MAX_IMPORT_BYTES + 1) if isinstance(file, UploadFile) else None
    finally:
        await form.close()
    if content is None:
        result = ImportBookResult(None, ImportRejection.EMPTY)
    else:
        result = await run_in_threadpool(book_service_of(request).import_book, content, replace)
    if result.imported is not None:
        response = RedirectResponse(f"/books/{result.imported.id}", status_code=302)
        notice = IMPORTED_WITHOUT_PASSAGES if result.passages_dropped else IMPORTED_REPLACED if result.replaced else IMPORTED
        set_notice(response, notice, result.imported.title)
        return response
    t = localizer_of(request)
    rejection = result.rejection or ImportRejection.INVALID
    conflict_note = None
    if rejection == ImportRejection.CONFLICT:
        conflict_note = t("import.conflict", titles=", ".join(f"“{title}”" for title in result.conflict_titles))
    return _render(request, file_error=_describe(t, rejection, result.detail), conflict_note=conflict_note, replace=replace)


def _render(request: Request, file_error: str | None = None, conflict_note: str | None = None, replace: bool = False) -> Response:
    context: dict[str, Any] = {
        "max_megabytes": MAX_MEGABYTES,
        "file_error": file_error,
        "conflict_note": conflict_note,
        "replace": replace,
    }
    return templates_of(request).response(request, "import.html", context)


def _describe(t: Localizer, rejection: ImportRejection, detail: str | None) -> str:
    if rejection == ImportRejection.TOO_LARGE:
        message = t("import.error.tooLarge", max=MAX_MEGABYTES)
    elif rejection in _ERRORS:
        message = t(_ERRORS[rejection])
    else:
        message = t("import.error.invalid", detail=detail or "")
    return t("import.error.prefix", message=message)

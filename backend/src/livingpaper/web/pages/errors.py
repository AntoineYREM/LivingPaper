"""The page of a request that cannot be answered, in the language of the visitor, with the status kept. Nothing of an exception
is ever shown. (Error.cshtml in .NET, with UseStatusCodePagesWithReExecute and UseExceptionHandler.)"""

import logging

from fastapi import Request
from starlette.exceptions import HTTPException
from starlette.responses import Response

from livingpaper.web.templating import templates_of

logger = logging.getLogger(__name__)


def error_page(request: Request, status_code: int, kind: str, reload_address: str = "/") -> Response:
    """kind: not_found (nothing at the address), expired_form (a form sent with a token that is no longer valid: nothing was
    done) or other (a refused request, or an error nobody foresaw)."""
    if request.method == "HEAD":
        return Response(status_code=status_code)
    context = {"kind": kind, "reload_address": reload_address, "is_error_page": True}
    return templates_of(request).response(request, "error.html", context, status_code=status_code)


async def http_error(request: Request, error: Exception) -> Response:
    if not isinstance(error, HTTPException) or error.status_code == 404:
        return error_page(request, 404, "not_found")
    response = error_page(request, error.status_code, "other")
    if error.headers:
        response.headers.update(error.headers)
    return response


async def invalid_request(request: Request, error: Exception) -> Response:
    """A request whose fields cannot be read (a number that is not one): refused, never explained with its content."""
    return error_page(request, 400, "other")


async def expired_form(request: Request, error: Exception) -> Response:
    return error_page(request, 400, "expired_form", page_of_the_form(request.url.path))


async def unexpected_error(request: Request, error: Exception) -> Response:
    """Outside development: an error nobody foresaw (a full disk, a bug) gets a page that shows nothing of it. Its type is
    logged, and the trace, which never holds a book text or a message: they are not put in exceptions."""
    logger.error("An unexpected error answered %s %s", request.method, request.url.path, exc_info=error)
    return error_page(request, 500, "other")


def page_of_the_form(path: str) -> str:
    """The path the expired form was posted to, without its handler. The choice of the language posts to an address that shows
    nothing by itself, and an address that starts with two slashes would lead to another site: both go to the library."""
    if path.startswith("//") or path.lower() == "/language":
        return "/"
    return path

"""Remembers the visitor's language in a cookie and sends them back where they were. The form carries the token of csrf.py, so
another site cannot switch a visitor's language."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.web.localization.languages import OfferedLanguages
from livingpaper.web.localization.middleware import LANGUAGE_COOKIE

router = APIRouter()

ONE_YEAR = 365 * 24 * 3600


@router.get("/language")
def language_by_hand() -> Response:
    """Opening the address by hand does nothing: go home."""
    return RedirectResponse("/", status_code=302)


@router.post("/language")
def choose_language(
    request: Request,
    code: Annotated[str | None, Form()] = None,
    return_url: Annotated[str | None, Form(alias="returnUrl")] = None,
) -> Response:
    offered: OfferedLanguages = request.app.state.offered_languages
    language = offered.find(code)
    if language is None:
        raise HTTPException(status_code=400)
    # Only an address of this site: otherwise anyone could send a visitor anywhere through this form.
    target = return_url if return_url is not None and is_local_url(return_url) else "/"
    response = RedirectResponse(target, status_code=302)
    response.set_cookie(
        LANGUAGE_COOKIE,
        language.code,
        max_age=ONE_YEAR,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


def is_local_url(url: str | None) -> bool:
    """As Url.IsLocalUrl: a path of this site ("/books"), never "//other.site" or "/\\other.site", which browsers read as another site."""
    if not url or not url.startswith("/"):
        return False
    if len(url) == 1:
        return True
    return url[1] not in "/\\" and not any(ord(char) < 32 for char in url)

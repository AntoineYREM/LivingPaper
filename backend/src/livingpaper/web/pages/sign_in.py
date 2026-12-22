"""Sign-in and sign-out of the admin, in platform mode only."""

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.admin_account import session_is_valid, sign_in, sign_out
from livingpaper.web.admin_guard import SESSION_COOKIE
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.language import is_local_url
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/sign-in")
def sign_in_page(request: Request, next: str | None = None) -> Response:
    _platform_only(request)
    if session_is_valid(request.app.state.admin_store, request.app.state.clock, request.cookies.get(SESSION_COOKIE)):
        return RedirectResponse(_after_sign_in(next), status_code=302)
    return _render(request, next_url=next if next and is_local_url(next) else "")


@router.post("/sign-in")
async def sign_in_post(request: Request, next: str | None = None) -> Response:
    _platform_only(request)
    form = await request.form()
    email = _text(form.get("email"))
    password = _text(form.get("password"))
    code = _text(form.get("code"))
    recovery = _text(form.get("recovery"))
    posted_next = _text(form.get("next")) or next
    # Only a keyed hash of the address is kept, as the privacy page says.
    ip = request.app.state.ip_hasher.hash_ip(request.client.host if request.client is not None else "unknown")
    result = await run_in_threadpool(
        sign_in,
        request.app.state.admin_store,
        request.app.state.passwords,
        request.app.state.clock,
        email,
        password,
        code,
        recovery,
        ip,
        request.app.state.dummy_password_hash,
    )
    if not result.ok or result.session_id is None:
        t = localizer_of(request)
        error = t("signIn.locked") if result.locked else t("signIn.failed")
        return _render(request, error=error, typed_email=email, next_url=posted_next if is_local_url(posted_next) else "")
    response = RedirectResponse(_after_sign_in(posted_next), status_code=302)
    response.set_cookie(
        SESSION_COOKIE,
        result.session_id,
        max_age=12 * 3600,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


@router.post("/sign-out")
def sign_out_post(request: Request) -> Response:
    _platform_only(request)
    sign_out(request.app.state.admin_store, request.cookies.get(SESSION_COOKIE))
    response = RedirectResponse("/sign-in", status_code=302)
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


def _platform_only(request: Request) -> None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)


def _after_sign_in(next_url: str | None) -> str:
    if next_url and is_local_url(next_url) and next_url not in {"/sign-in", "/sign-out"}:
        return next_url
    return "/settings"


def _render(request: Request, error: str | None = None, typed_email: str = "", next_url: str | None = "") -> Response:
    return templates_of(request).response(
        request,
        "sign_in.html",
        {"error": error, "typed_email": typed_email, "next_url": next_url or ""},
    )


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""

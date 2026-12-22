"""The sign-in page of platform mode, the same for the admin and the teachers: an e-mail and a password. The admin then gives a
code of the authenticator app on a second page; a teacher goes straight to their classes."""

from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.admin_account import check_password, session_is_valid, sign_in, sign_out
from livingpaper.application.teacher_account import teacher_session_is_valid, teacher_sign_in
from livingpaper.domain.accounts import normalize_email
from livingpaper.web.admin_guard import SESSION_COOKIE
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.language import is_local_url
from livingpaper.web.second_step import end_second_step, second_step_is_open, start_second_step
from livingpaper.web.teacher_session import TEACHER_COOKIE, set_teacher_cookie
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/sign-in")
def sign_in_page(request: Request, next: str | None = None) -> Response:
    _platform_only(request)
    state = request.app.state
    if session_is_valid(state.admin_store, state.clock, request.cookies.get(SESSION_COOKIE)):
        return RedirectResponse(_after_sign_in(next), status_code=302)
    if teacher_session_is_valid(state.teachers, state.clock, request.cookies.get(TEACHER_COOKIE)):
        return RedirectResponse(_after_teacher_sign_in(next), status_code=302)
    return _render(request, next_url=_local(next))


@router.post("/sign-in")
async def sign_in_post(request: Request, next: str | None = None) -> Response:
    _platform_only(request)
    form = await request.form()
    email = _text(form.get("email"))
    password = _text(form.get("password"))
    code = _text(form.get("code"))
    recovery = _text(form.get("recovery"))
    next_url = _local(_text(form.get("next")) or next)
    state = request.app.state
    admin = await run_in_threadpool(state.admin_store.get)
    if code or recovery:
        # Everything in one go, as a password manager can send it.
        return await _finish(request, email, password, code, recovery, next_url)
    if admin is not None and admin.email == normalize_email(email):
        checked = await run_in_threadpool(
            check_password,
            state.admin_store,
            state.passwords,
            state.clock,
            email,
            password,
            _ip_key(request),
            state.dummy_password_hash,
        )
        if checked.ok:
            response = RedirectResponse(_with_next("/sign-in/code", next_url), status_code=302)
            start_second_step(request, response)
            return response
        return _refused(request, checked.locked, email, next_url)
    teacher = await run_in_threadpool(
        teacher_sign_in,
        state.teachers,
        state.passwords,
        state.clock,
        email,
        password,
        _ip_key(request),
        state.dummy_password_hash,
    )
    if not teacher.ok or teacher.session_id is None:
        return _refused(request, teacher.locked, email, next_url)
    response = RedirectResponse(_after_teacher_sign_in(next_url), status_code=302)
    set_teacher_cookie(request, response, teacher.session_id)
    return response


@router.get("/sign-in/code")
def code_page(request: Request, next: str | None = None) -> Response:
    _platform_only(request)
    if not second_step_is_open(request):
        return RedirectResponse(_with_next("/sign-in", _local(next)), status_code=302)
    return _code(request, None, _local(next))


@router.post("/sign-in/code")
async def code_post(request: Request, next: str | None = None) -> Response:
    _platform_only(request)
    form = await request.form()
    next_url = _local(_text(form.get("next")) or next)
    admin = await run_in_threadpool(request.app.state.admin_store.get)
    if admin is None or not second_step_is_open(request):
        return RedirectResponse(_with_next("/sign-in", next_url), status_code=302)
    return await _finish(
        request, admin.email, "", _text(form.get("code")), _text(form.get("recovery")), next_url, password_checked=True
    )


async def _finish(
    request: Request, email: str, password: str, code: str, recovery: str, next_url: str, password_checked: bool = False
) -> Response:
    state = request.app.state
    result = await run_in_threadpool(
        sign_in,
        state.admin_store,
        state.passwords,
        state.clock,
        email,
        password,
        code,
        recovery,
        _ip_key(request),
        state.dummy_password_hash,
        password_checked,
    )
    if not result.ok or result.session_id is None:
        if not password_checked:
            return _refused(request, result.locked, email, next_url)
        t = localizer_of(request)
        return _code(request, t("signIn.locked") if result.locked else t("signIn.codeFailed"), next_url)
    response = RedirectResponse(_after_sign_in(next_url), status_code=302)
    response.set_cookie(
        SESSION_COOKIE,
        result.session_id,
        max_age=12 * 3600,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    end_second_step(response)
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
    if next_url and is_local_url(next_url) and not next_url.startswith(("/sign-in", "/sign-out", "/teacher")):
        return next_url
    return "/settings"


def _after_teacher_sign_in(next_url: str | None) -> str:
    """Back to the page of a class, and to nothing else: the other pages that ask to sign in are those of the admin."""
    if next_url and is_local_url(next_url) and next_url.startswith("/teacher/classes/"):
        return next_url
    return "/teacher"


def _local(next_url: str | None) -> str:
    return next_url if next_url and is_local_url(next_url) else ""


def _with_next(address: str, next_url: str) -> str:
    return f"{address}?next={quote(next_url, safe='/')}" if next_url else address


def _ip_key(request: Request) -> str:
    """Only a keyed hash of the address is kept, as the privacy page says."""
    hashed: str = request.app.state.ip_hasher.hash_ip(request.client.host if request.client is not None else "unknown")
    return hashed


def _refused(request: Request, locked: bool, email: str, next_url: str) -> Response:
    t = localizer_of(request)
    return _render(request, t("signIn.locked") if locked else t("signIn.failed"), email, next_url)


def _render(request: Request, error: str | None = None, typed_email: str = "", next_url: str = "") -> Response:
    return templates_of(request).response(
        request, "sign_in.html", {"error": error, "typed_email": typed_email, "next_url": next_url}
    )


def _code(request: Request, error: str | None, next_url: str) -> Response:
    return templates_of(request).response(request, "sign_in_code.html", {"error": error, "next_url": next_url})


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""

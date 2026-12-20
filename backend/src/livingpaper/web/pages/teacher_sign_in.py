"""Teacher sign-in, sign-out and the forgotten-password page, in platform mode only."""

from fastapi import APIRouter, HTTPException, Request
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.teacher_account import (
    RequestResult,
    ask_reset,
    notify_reset,
    teacher_session_is_valid,
    teacher_sign_in,
    teacher_sign_out,
)
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.teacher_session import TEACHER_COOKIE, TEACHER_SESSION_SECONDS
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/teacher/sign-in")
def teacher_sign_in_page(request: Request) -> Response:
    _platform_only(request)
    if teacher_session_is_valid(request.app.state.teachers, request.app.state.clock, request.cookies.get(TEACHER_COOKIE)):
        return RedirectResponse("/teacher", status_code=302)
    return _sign_in_render(request)


@router.post("/teacher/sign-in")
async def teacher_sign_in_post(request: Request) -> Response:
    _platform_only(request)
    form = await request.form()
    email = _text(form.get("email"))
    password = _text(form.get("password"))
    ip = request.client.host if request.client is not None else "unknown"
    ip_key = request.app.state.ip_hasher.hash_ip(ip)
    result = await run_in_threadpool(
        teacher_sign_in,
        request.app.state.teachers,
        request.app.state.passwords,
        request.app.state.clock,
        email,
        password,
        ip_key,
        request.app.state.dummy_password_hash,
    )
    if not result.ok or result.session_id is None:
        t = localizer_of(request)
        error = t("teacherSignIn.locked") if result.locked else t("teacherSignIn.failed")
        return _sign_in_render(request, error=error, typed_email=email)
    response = RedirectResponse("/teacher", status_code=302)
    _set_teacher_cookie(request, response, result.session_id)
    return response


@router.post("/teacher/sign-out")
def teacher_sign_out_post(request: Request) -> Response:
    _platform_only(request)
    teacher_sign_out(request.app.state.teachers, request.cookies.get(TEACHER_COOKIE))
    response = RedirectResponse("/teacher/sign-in", status_code=302)
    response.delete_cookie(
        TEACHER_COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


@router.get("/teacher/forgot-password")
def forgot_page(request: Request) -> Response:
    _platform_only(request)
    return _forgot_render(request)


@router.post("/teacher/forgot-password")
async def forgot_post(request: Request) -> Response:
    _platform_only(request)
    form = await request.form()
    email = _text(form.get("email"))
    ip = request.client.host if request.client is not None else "unknown"
    ip_key = request.app.state.ip_hasher.hash_ip(ip)
    asked = await run_in_threadpool(
        ask_reset,
        request.app.state.teachers,
        request.app.state.clock,
        email,
        ip_key,
    )
    t = localizer_of(request)
    if asked.result == RequestResult.LIMITED:
        return _forgot_render(request, error=t("teacherForgot.limited"))
    response = _forgot_render(request, sent=True)
    if asked.teacher is not None:
        response.background = BackgroundTask(notify_reset, request.app.state.mail, asked.teacher)
    return response


def _platform_only(request: Request) -> None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)


def _sign_in_render(request: Request, error: str | None = None, typed_email: str = "") -> Response:
    return templates_of(request).response(request, "teacher_sign_in.html", {"error": error, "typed_email": typed_email})


def _forgot_render(request: Request, error: str | None = None, sent: bool = False) -> Response:
    return templates_of(request).response(request, "teacher_forgot.html", {"error": error, "sent": sent})


def _set_teacher_cookie(request: Request, response: Response, session_id: str) -> None:
    response.set_cookie(
        TEACHER_COOKIE,
        session_id,
        max_age=TEACHER_SESSION_SECONDS,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""

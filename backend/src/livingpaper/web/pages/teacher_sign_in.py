"""The sign-out of a teacher and the forgotten-password page, in platform mode only. Teachers sign in on the page of sign_in.py."""

from fastapi import APIRouter, HTTPException, Request
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.teacher_account import RequestResult, ask_reset, notify_reset, teacher_sign_out
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.teacher_session import TEACHER_COOKIE
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/teacher/sign-in")
def old_sign_in_page(request: Request) -> Response:
    """The address of the first e-mails and bookmarks."""
    _platform_only(request)
    return RedirectResponse("/sign-in", status_code=302)


@router.post("/teacher/sign-out")
def teacher_sign_out_post(request: Request) -> Response:
    _platform_only(request)
    teacher_sign_out(request.app.state.teachers, request.cookies.get(TEACHER_COOKIE))
    response = RedirectResponse("/sign-in", status_code=302)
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


def _forgot_render(request: Request, error: str | None = None, sent: bool = False) -> Response:
    return templates_of(request).response(request, "teacher_forgot.html", {"error": error, "sent": sent})


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""

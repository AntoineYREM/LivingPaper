"""The invitation and the password-reset links: GET never consumes the token, POST does."""

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.teacher_account import (
    inspect_password_link,
    set_password_from_link,
    start_teacher_session,
)
from livingpaper.domain.accounts import password_is_valid
from livingpaper.domain.mail import INVITATION, RESET_PURPOSE
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.teacher_sign_in import _set_teacher_cookie
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/invitation")
def invitation_page(request: Request, token: str | None = None) -> Response:
    return _link_page(request, token, INVITATION, "invitation.html")


@router.post("/invitation")
async def invitation_post(request: Request, token: str | None = None) -> Response:
    return await _link_post(request, token, INVITATION, "invitation.html", sign_in=True)


@router.get("/reset-password")
def reset_page(request: Request, token: str | None = None) -> Response:
    return _link_page(request, token, RESET_PURPOSE, "reset_password.html")


@router.post("/reset-password")
async def reset_post(request: Request, token: str | None = None) -> Response:
    return await _link_post(request, token, RESET_PURPOSE, "reset_password.html", sign_in=False)


def _link_page(request: Request, token: str | None, purpose: str, template: str) -> Response:
    _platform_only(request)
    status = inspect_password_link(request.app.state.mail, token or "", purpose)
    return templates_of(request).response(request, template, {"status": status, "token": token or "", "error": None})


async def _link_post(request: Request, token: str | None, purpose: str, template: str, sign_in: bool) -> Response:
    _platform_only(request)
    form = await request.form()
    password = _text(form.get("password"))
    confirm = _text(form.get("password_confirm"))
    posted = _text(form.get("token")) or (token or "")
    t = localizer_of(request)
    status = inspect_password_link(request.app.state.mail, posted, purpose)
    if status != "ok":
        return templates_of(request).response(request, template, {"status": status, "token": posted, "error": None})
    if password != confirm or not password_is_valid(password):
        error = t("passwordLink.mismatch") if password != confirm else t("passwordLink.invalid")
        return templates_of(request).response(request, template, {"status": "ok", "token": posted, "error": error})
    result = await run_in_threadpool(
        set_password_from_link,
        request.app.state.teachers,
        request.app.state.mail,
        request.app.state.passwords,
        request.app.state.clock,
        posted,
        purpose,
        password,
    )
    if result != "ok":
        return templates_of(request).response(request, template, {"status": result, "token": posted, "error": None})
    if not sign_in:
        return RedirectResponse("/teacher/sign-in", status_code=302)
    seen = request.app.state.mail.inspect_link(posted)
    email = seen.person
    account = request.app.state.teachers.account_by_email(email) if email else None
    if account is None:
        return RedirectResponse("/teacher/sign-in", status_code=302)
    session_id = start_teacher_session(request.app.state.teachers, request.app.state.clock, account)
    response = RedirectResponse("/teacher", status_code=302)
    _set_teacher_cookie(request, response, session_id)
    return response


def _platform_only(request: Request) -> None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""

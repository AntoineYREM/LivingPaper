"""The admin pages of teacher requests and of teacher accounts."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.application.teacher_account import (
    approve_request,
    disable_teacher,
    enable_teacher,
    refuse_request,
    send_invitation,
    send_reset,
)
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/admin/teacher-requests")
def request_list(request: Request, notice: str | None = None) -> Response:
    _platform_only(request)
    return _requests(request, notice)


@router.post("/admin/teacher-requests/{request_id}/approve")
def approve(request: Request, request_id: str) -> Response:
    _platform_only(request)
    sent = approve_request(request.app.state.teachers, request.app.state.mail, request.app.state.clock, request_id)
    if not sent:
        return RedirectResponse("/admin/teacher-requests?notice=mail", status_code=302)
    return RedirectResponse("/admin/teacher-requests", status_code=302)


@router.post("/admin/teacher-requests/{request_id}/refuse")
def refuse(request: Request, request_id: str) -> Response:
    _platform_only(request)
    refuse_request(request.app.state.teachers, request_id)
    return RedirectResponse("/admin/teacher-requests", status_code=302)


@router.get("/admin/teachers")
def teacher_list(request: Request, notice: str | None = None) -> Response:
    _platform_only(request)
    return _teachers(request, notice)


@router.post("/admin/teachers/{teacher_id}/disable")
def disable(request: Request, teacher_id: str) -> Response:
    _platform_only(request)
    disable_teacher(request.app.state.teachers, teacher_id)
    request.app.state.students.end_teacher_sessions(teacher_id)
    return RedirectResponse("/admin/teachers", status_code=302)


@router.post("/admin/teachers/{teacher_id}/enable")
def enable(request: Request, teacher_id: str) -> Response:
    _platform_only(request)
    enable_teacher(request.app.state.teachers, teacher_id)
    return RedirectResponse("/admin/teachers", status_code=302)


@router.post("/admin/teachers/{teacher_id}/invite")
def invite(request: Request, teacher_id: str) -> Response:
    _platform_only(request)
    sent = send_invitation(request.app.state.teachers, request.app.state.mail, teacher_id)
    target = "/admin/teachers?notice=mail" if not sent else "/admin/teachers"
    return RedirectResponse(target, status_code=302)


@router.post("/admin/teachers/{teacher_id}/reset")
def reset(request: Request, teacher_id: str) -> Response:
    _platform_only(request)
    sent = send_reset(request.app.state.teachers, request.app.state.mail, teacher_id)
    target = "/admin/teachers?notice=mail" if not sent else "/admin/teachers"
    return RedirectResponse(target, status_code=302)


def _platform_only(request: Request) -> None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)


def _requests(request: Request, notice: str | None) -> Response:
    t = localizer_of(request)
    mail_error = t("admin.teachers.mailFailed") if notice == "mail" else None
    return templates_of(request).response(
        request,
        "admin_teacher_requests.html",
        {"requests": request.app.state.teachers.list_requests(), "mail_error": mail_error},
    )


def _teachers(request: Request, notice: str | None) -> Response:
    t = localizer_of(request)
    mail_error = t("admin.teachers.mailFailed") if notice == "mail" else None
    return templates_of(request).response(
        request,
        "admin_teachers.html",
        {"teachers": request.app.state.teachers.list_accounts(), "mail_error": mail_error},
    )

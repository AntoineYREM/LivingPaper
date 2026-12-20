"""The page of a signed-in teacher, until classes exist."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.application.teacher_account import teacher_session_is_valid
from livingpaper.web.teacher_session import TEACHER_COOKIE
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/teacher")
def teacher_home(request: Request) -> Response:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)
    teacher = teacher_session_is_valid(request.app.state.teachers, request.app.state.clock, request.cookies.get(TEACHER_COOKIE))
    if teacher is None:
        return RedirectResponse("/teacher/sign-in", status_code=302)
    return templates_of(request).response(request, "teacher_home.html", {"teacher": teacher})

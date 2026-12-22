"""The cookie of a teacher session, distinct from the admin session."""

from fastapi import Request
from starlette.responses import Response

TEACHER_COOKIE = "lp_teacher"
TEACHER_SESSION_SECONDS = 30 * 24 * 3600


def set_teacher_cookie(request: Request, response: Response, session_id: str) -> None:
    response.set_cookie(
        TEACHER_COOKIE,
        session_id,
        max_age=TEACHER_SESSION_SECONDS,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )

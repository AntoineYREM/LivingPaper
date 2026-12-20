"""The public form "I am a teacher", in platform mode only."""

from fastapi import APIRouter, HTTPException, Request
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response

from livingpaper.application.teacher_account import RequestResult, notify_admin_of_request, request_teacher_account
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/teacher-request")
def teacher_request_page(request: Request) -> Response:
    _platform_only(request)
    return _render(request)


@router.post("/teacher-request")
async def teacher_request_post(request: Request) -> Response:
    _platform_only(request)
    form = await request.form()
    name = _text(form.get("name"))
    email = _text(form.get("email"))
    school = _text(form.get("school"))
    t = localizer_of(request)
    ip = request.client.host if request.client is not None else "unknown"
    ip_key = request.app.state.ip_hasher.hash_ip(ip)
    turnstile = getattr(request.app.state, "turnstile", None)
    token = _text(form.get("cf-turnstile-response"))
    if turnstile is not None and (not token.strip() or not await turnstile.verify(token, ip)):
        return _render(request, error=t("teacherRequest.turnstile"), name=name, email=email, school=school)
    outcome = await run_in_threadpool(
        request_teacher_account,
        request.app.state.teachers,
        request.app.state.admin_store,
        request.app.state.clock,
        name,
        email,
        school,
        t.language,
        ip_key,
    )
    if outcome.result == RequestResult.LIMITED:
        return _render(request, error=t("teacherRequest.limited"), name=name, email=email, school=school)
    if outcome.result == RequestResult.INVALID:
        return _render(request, error=t("teacherRequest.invalid"), name=name, email=email, school=school)
    response = _render(request, received=True)
    admin = request.app.state.admin_store.get()
    if outcome.created is not None and admin is not None:
        response.background = BackgroundTask(notify_admin_of_request, request.app.state.mail, admin.email, outcome.created)
    return response


def _platform_only(request: Request) -> None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)


def _render(
    request: Request,
    error: str | None = None,
    received: bool = False,
    name: str = "",
    email: str = "",
    school: str = "",
) -> Response:
    site = getattr(request.app.state.settings, "turnstile_site_key", None) or ""
    secret = getattr(request.app.state.settings, "turnstile_secret_key", None) or ""
    return templates_of(request).response(
        request,
        "teacher_request.html",
        {
            "error": error,
            "received": received,
            "typed_name": name,
            "typed_email": email,
            "typed_school": school,
            "turnstile_site_key": site if site and secret else "",
        },
    )


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""

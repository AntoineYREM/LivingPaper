"""In platform mode, the admin pages and every change of data need the admin session."""

from urllib.parse import quote

from starlette.requests import HTTPConnection
from starlette.responses import RedirectResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from livingpaper.application.admin_account import session_is_valid
from livingpaper.application.teacher_account import teacher_session_is_valid
from livingpaper.domain.book import BookId
from livingpaper.web.pages.language import is_local_url
from livingpaper.web.student_session import STUDENT_COOKIE
from livingpaper.web.teacher_session import TEACHER_COOKIE

SESSION_COOKIE = "lp_session"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
OPEN_PATHS = frozenset(
    {
        "/sign-in",
        "/sign-in/code",
        "/sign-out",
        "/language",
        "/teacher-request",
        "/teacher/sign-in",
        "/teacher/sign-out",
        "/teacher/forgot-password",
        "/invitation",
        "/reset-password",
        "/privacy",
        "/class",
        "/class/code",
        "/class/sign-out",
    }
)


def needs_admin(method: str, path: str) -> bool:
    if path in OPEN_PATHS or path.startswith("/css/") or path.startswith("/js/") or path.startswith("/fonts/"):
        return False
    if path == "/teacher" or path.startswith("/teacher/"):
        return False
    admin_pages = {"/settings", "/add", "/import", "/design", "/admin"}
    if path in admin_pages or path.startswith("/settings/") or path.startswith("/design/") or path.startswith("/admin/"):
        return True
    if path.startswith("/books/") and path.endswith("/export"):
        return True
    if method not in SAFE_METHODS:
        return not path.endswith("/chat")
    return False


def _hidden_from_visitor(connection: HTTPConnection, path: str) -> bool:
    """A book that exists and is not offered to the public is not shown to a visitor: every URL of it answers 404.
    A student sees only the usable books of their class, a teacher also those offered to classes. A missing book stays a missing
    book, so an admin POST to it is still refused as 403."""
    if not path.startswith("/books/"):
        return False
    parsed = BookId.try_parse(path[len("/books/") :].split("/", 1)[0])
    if parsed is None:
        return False
    if connection.app.state.library.find(parsed) is None:
        return False
    student = getattr(connection.state, "student", None)
    if student is not None:
        return str(parsed) not in connection.app.state.classes.usable_books(student.class_id)
    offer = connection.app.state.platform_offer
    if getattr(connection.state, "teacher", None) is not None and offer.is_offered_to_classes(str(parsed)):
        return False
    return not offer.is_offered_to_public(str(parsed))


def sign_in_redirect(path: str, query: str) -> RedirectResponse:
    target = path if not query else f"{path}?{query}"
    location = "/sign-in"
    if is_local_url(target) and target not in {"/sign-in", "/sign-out"}:
        location = f"/sign-in?next={quote(target, safe='/?=&')}"
    return RedirectResponse(location, status_code=302)


class AdminGuardMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        connection = HTTPConnection(scope)
        method = str(scope.get("method", "GET"))
        settings = connection.app.state.settings
        session_id = connection.cookies.get(SESSION_COOKIE)
        signed_in = False
        if settings.mode == "platform":
            signed_in = session_is_valid(connection.app.state.admin_store, connection.app.state.clock, session_id)
        connection.state.admin_signed_in = signed_in
        teacher = None
        if settings.mode == "platform" and not signed_in:
            teacher = teacher_session_is_valid(
                connection.app.state.teachers, connection.app.state.clock, connection.cookies.get(TEACHER_COOKIE)
            )
        connection.state.teacher_signed_in = teacher is not None
        connection.state.teacher = teacher
        student = None
        if settings.mode == "platform" and not signed_in and teacher is None:
            students = getattr(connection.app.state, "students", None)
            if students is not None:
                student = students.session_student(connection.cookies.get(STUDENT_COOKIE))
        connection.state.student = student
        connection.state.student_signed_in = student is not None
        if settings.mode == "platform" and not signed_in and _hidden_from_visitor(connection, connection.url.path):
            hidden = Response(status_code=404)
            await hidden(scope, receive, send)
            return
        # The session of a teacher ended: the sign-in page, not "nothing at this address". Anyone signed in keeps the 404.
        if (
            settings.mode == "platform"
            and method in SAFE_METHODS
            and connection.url.path.startswith("/teacher/classes/")
            and not (signed_in or teacher or student)
        ):
            await sign_in_redirect(connection.url.path, connection.url.query)(scope, receive, send)
            return
        if settings.mode == "platform" and needs_admin(method, connection.url.path) and not signed_in:
            if method in SAFE_METHODS:
                refused: Response = sign_in_redirect(connection.url.path, connection.url.query)
            else:
                refused = Response(status_code=403)
            await refused(scope, receive, send)
            return
        await self.app(scope, receive, send)

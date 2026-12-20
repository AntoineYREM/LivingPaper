"""The visitor id of platform mode, shared with PAPER-147: a random value in the cookie lp_visitor.

Set only in platform mode, and only for a visitor (not for the admin). A received value that is not a valid id is ignored
and replaced. The id is never logged with a message."""

import re
import secrets

from fastapi import Request
from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from livingpaper.application.admin_account import session_is_valid
from livingpaper.web.admin_guard import SESSION_COOKIE

COOKIE_NAME = "lp_visitor"
# secrets.token_urlsafe(32): 43 characters of base64url.
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")
# One year, as the specification keeps the cookie.
MAX_AGE = 365 * 24 * 3600


def is_valid_visitor_id(value: object) -> bool:
    return isinstance(value, str) and TOKEN_PATTERN.fullmatch(value) is not None


def valid_visitor_id(value: str | None) -> bool:
    return is_valid_visitor_id(value)


def visitor_id(request: Request) -> str:
    """The visitor id of this request. In platform mode a visitor always has one, set by the middleware."""
    found = getattr(request.state, "visitor_id", None)
    if is_valid_visitor_id(found):
        return str(found)
    cookie = request.cookies.get(COOKIE_NAME)
    if is_valid_visitor_id(cookie):
        return str(cookie)
    raise RuntimeError("No visitor id on this request.")


class VisitorIdMiddleware:
    """Gives each visitor of platform mode a stable id, and writes the cookie when it is new or was not valid."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        connection = HTTPConnection(scope)
        settings = connection.app.state.settings
        issued: str | None = None
        if settings.mode == "platform" and not _admin_signed_in(connection) and not _student_signed_in(connection):
            received = connection.cookies.get(COOKIE_NAME)
            if is_valid_visitor_id(received):
                connection.state.visitor_id = received
            else:
                issued = secrets.token_urlsafe(32)
                connection.state.visitor_id = issued
        secure = connection.url.scheme == "https"

        async def send_with_cookie(message: Message) -> None:
            if issued is not None and message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                cookie = f"{COOKIE_NAME}={issued}; Path=/; Max-Age={MAX_AGE}; HttpOnly; SameSite=Lax" + (
                    "; Secure" if secure else ""
                )
                headers.append("Set-Cookie", cookie)
            await send(message)

        await self.app(scope, receive, send_with_cookie)


# PAPER-147 named the same middleware this way.
VisitorCookieMiddleware = VisitorIdMiddleware


def _admin_signed_in(connection: HTTPConnection) -> bool:
    if getattr(connection.state, "admin_signed_in", False):
        return True
    session_id = connection.cookies.get(SESSION_COOKIE)
    return session_is_valid(connection.app.state.admin_store, connection.app.state.clock, session_id)


def _student_signed_in(connection: HTTPConnection) -> bool:
    return getattr(connection.state, "student", None) is not None

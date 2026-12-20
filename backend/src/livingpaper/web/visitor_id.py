"""The visitor id of platform mode: a random value in a cookie, set only for visitors."""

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
MAX_AGE = 365 * 24 * 3600


def valid_visitor_id(value: str | None) -> bool:
    return isinstance(value, str) and TOKEN_PATTERN.fullmatch(value) is not None


def visitor_id(request: Request) -> str:
    found = getattr(request.state, "visitor_id", None)
    if valid_visitor_id(found if isinstance(found, str) else None):
        return str(found)
    cookie = request.cookies.get(COOKIE_NAME)
    if valid_visitor_id(cookie):
        return str(cookie)
    fresh = secrets.token_urlsafe(32)
    request.state.visitor_id = fresh
    return fresh


class VisitorCookieMiddleware:
    """Gives each visitor of platform mode a cookie. Personal mode and the signed-in admin get none."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        connection = HTTPConnection(scope)
        settings = connection.app.state.settings
        assigned: str | None = None
        if settings.mode == "platform" and not _admin_signed_in(connection):
            existing = connection.cookies.get(COOKIE_NAME)
            assigned = existing if valid_visitor_id(existing) else secrets.token_urlsafe(32)
            connection.state.visitor_id = assigned
            set_cookie = existing != assigned
        else:
            set_cookie = False

        async def send_with_cookie(message: Message) -> None:
            if set_cookie and assigned is not None and message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                secure = "; Secure" if connection.url.scheme == "https" else ""
                headers.append(
                    "Set-Cookie",
                    f"{COOKIE_NAME}={assigned}; Path=/; Max-Age={MAX_AGE}; HttpOnly; SameSite=Lax{secure}",
                )
            await send(message)

        await self.app(scope, receive, send_with_cookie)


def _admin_signed_in(connection: HTTPConnection) -> bool:
    if getattr(connection.state, "admin_signed_in", False):
        return True
    session_id = connection.cookies.get(SESSION_COOKIE)
    return session_is_valid(connection.app.state.admin_store, connection.app.state.clock, session_id)

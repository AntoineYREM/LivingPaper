"""Protection against cross-site request forgery (CSRF), which ASP.NET Core gave for free and FastAPI does not.

The "double submit" pattern: a random token lives in a cookie that scripts cannot read (HttpOnly) and that other sites do not
get to send along with their own forms (SameSite=Lax); every form carries the same token in a hidden field, and the chat sends
it in a header. A request that changes something is accepted only when the two are equal. Another site can write a form that
posts here, but it can neither read the token nor set the cookie, so it cannot make them match.

The names of the field and of the header are the ones of ASP.NET, so the scripts (chat.js) stay as they are."""

import hmac
import re
import secrets

from fastapi import Request
from markupsafe import Markup, escape
from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send

COOKIE_NAME = "lp_csrf"
FIELD_NAME = "__RequestVerificationToken"
HEADER_NAME = "RequestVerificationToken"

# Methods that change nothing need no token.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
FORM_TYPES = ("application/x-www-form-urlencoded", "multipart/form-data")
# secrets.token_urlsafe(32): 43 characters of base64url.
TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}")


class ExpiredFormError(Exception):
    """A form or a message refused because its token is missing or does not match: most often a page left open too long, or
    opened before the cookie was cleared."""


class _Token:
    def __init__(self, existing: str | None) -> None:
        self.is_new = existing is None
        self.value = existing or secrets.token_urlsafe(32)
        self.used = False


class CsrfCookieMiddleware:
    """Gives each request its token: the one of the cookie, or a new one. A new token is sent in a cookie only when a page used it
    (a form, the chat), so the style sheets and pictures set no cookie."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        connection = HTTPConnection(scope)
        existing = connection.cookies.get(COOKIE_NAME)
        token = _Token(existing if existing and TOKEN_PATTERN.fullmatch(existing) else None)
        connection.state.csrf = token

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start" and token.is_new and token.used:
                headers = MutableHeaders(scope=message)
                # No Secure flag: the application is self-hosted and often reached over plain http on a local network.
                headers.append("Set-Cookie", f"{COOKIE_NAME}={token.value}; Path=/; HttpOnly; SameSite=Lax")
            await send(message)

        await self.app(scope, receive, send_with_cookie)


def csrf_token(request: Request) -> str:
    token: _Token = request.state.csrf
    token.used = True
    return token.value


def csrf_input(request: Request) -> Markup:
    """The hidden field every form of the pages carries: {{ csrf_input() }} in a template."""
    return Markup('<input type="hidden" name="{}" value="{}">').format(FIELD_NAME, escape(csrf_token(request)))


async def verify_csrf(request: Request) -> None:
    """A dependency of the whole application: every request that may change something must carry the token of its cookie."""
    if request.method in SAFE_METHODS:
        return
    expected = request.cookies.get(COOKIE_NAME)
    sent: object = request.headers.get(HEADER_NAME)
    if sent is None and request.headers.get("content-type", "").startswith(FORM_TYPES):
        # The form is read once and kept by Starlette: the route reads the same one.
        sent = (await request.form()).get(FIELD_NAME)
    if not expected or not isinstance(sent, str) or not hmac.compare_digest(expected.encode(), sent.encode()):
        # A file sent with the refused form waits in a temporary file: the route that would remove it does not run.
        await request.close()
        raise ExpiredFormError

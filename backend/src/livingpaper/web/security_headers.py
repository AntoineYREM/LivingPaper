"""What every answer tells the browser: never shown inside a frame of another site (a click there could press a button of this
one), and never read as another type than the one it says. ASP.NET sent the first one with its antiforgery."""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_HEADERS = {"X-Frame-Options": "SAMEORIGIN", "X-Content-Type-Options": "nosniff"}
TURNSTILE_ORIGIN = "https://challenges.cloudflare.com"
# Added only when Turnstile is configured: its script and its frame come from Cloudflare, nothing else does.
# A script tag of type application/json is data: the chat texts stay readable without allowing inline scripts.
TURNSTILE_CSP = (
    "default-src 'self'; "
    f"script-src 'self' {TURNSTILE_ORIGIN}; "
    f"frame-src {TURNSTILE_ORIGIN}; "
    f"connect-src 'self' {TURNSTILE_ORIGIN}; "
    "style-src 'self'; img-src 'self' data:; font-src 'self'"
)

# Pages that show a code, a link or a name typed before anyone is signed in.
PRIVATE_PATHS = ("/sign-in", "/invitation", "/reset-password", "/class")


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _HEADERS.items():
                    if name not in headers:
                        headers[name] = value
                if _turnstile_on(scope) and "Content-Security-Policy" not in headers:
                    headers["Content-Security-Policy"] = TURNSTILE_CSP
                if _is_private_page(scope, headers) and "Cache-Control" not in headers:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _is_private_page(scope: Scope, headers: MutableHeaders) -> bool:
    """A page of someone signed in, or of a sign-in. On a shared computer (a school), the browser must not show it again with the
    Back button once that person left."""
    if not headers.get("content-type", "").startswith("text/html"):
        return False
    # Written by AdminGuardMiddleware, in platform mode only.
    state = scope.get("state", {})
    if any(state.get(name) for name in ("admin_signed_in", "teacher_signed_in", "student_signed_in")):
        return True
    return any(scope["path"] == path or scope["path"].startswith(f"{path}/") for path in PRIVATE_PATHS)


def _turnstile_on(scope: Scope) -> bool:
    app = scope.get("app")
    settings = getattr(getattr(app, "state", None), "settings", None)
    site = getattr(settings, "turnstile_site_key", None) or ""
    secret = getattr(settings, "turnstile_secret_key", None) or ""
    return bool(site and secret)

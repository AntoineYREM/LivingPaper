"""Decides the language of each request and tells the world about it: the response carries Content-Language, and says it varies
with the cookie and the browser language, so a shared cache never serves one language to a visitor who asked for another."""

from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection, Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.languages import OfferedLanguages, resolve_language
from livingpaper.web.localization.localizer import Localizer

# The cookie that remembers the visitor's choice. It only holds a language code: strictly functional, no consent banner needed.
LANGUAGE_COOKIE = "lp_lang"


class LanguageMiddleware:
    def __init__(self, app: ASGIApp, offered: OfferedLanguages, catalog: TranslationCatalog) -> None:
        self.app = app
        self.offered = offered
        self.catalog = catalog

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        connection = HTTPConnection(scope)
        code = resolve_language(connection.cookies.get(LANGUAGE_COOKIE), connection.headers.get("accept-language"), self.offered)
        connection.state.localizer = Localizer(self.catalog, code)

        async def send_with_language(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Language"] = code
                headers.add_vary_header("Accept-Language")
                headers.add_vary_header("Cookie")
            await send(message)

        await self.app(scope, receive, send_with_language)


def localizer_of(request: Request) -> Localizer:
    """The texts in the language of this request (t in the templates)."""
    localizer: Localizer = request.state.localizer
    return localizer

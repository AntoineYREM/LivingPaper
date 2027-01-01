"""One address per page (PAPER-59): the addresses are in lowercase and plural (/books/{id}/characters/{position}/chat). An address
with capitals, or one of the old singular ones (/Book/{id}), is sent for good (301) to the canonical one, with the query string
kept. Only reads (GET, HEAD) are redirected: a form posted to an old address is not sent somewhere else."""

from starlette.datastructures import URL
from starlette.responses import RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

# The segments that were singular before: /Book/{id}/Character/{position} became /books/{id}/characters/{position}.
PLURALS = {"book": "books", "character": "characters"}


def canonical_path(path: str) -> str:
    segments = path.split("/")
    # The files of static/ (a dot in the last segment) keep their name.
    if "." in segments[-1]:
        return path
    result = []
    for index, segment in enumerate(segments):
        lower = segment.lower()
        # Only the name of a resource is made plural, never an identifier: /books/book is the book whose id is "book".
        is_name = index == 1 or (index == 3 and segments[1].lower().startswith("book"))
        result.append(PLURALS.get(lower, lower) if is_name else lower)
    return "/".join(result)


class CanonicalAddressMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            path = scope["path"]
            canonical = canonical_path(path)
            # "//Site.com/a" is not a page here, and a browser reads "//site.com/a" as the address of another site.
            if canonical != path and not canonical.startswith("//"):
                query = URL(scope=scope).query
                response = RedirectResponse(canonical + (f"?{query}" if query else ""), status_code=301)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

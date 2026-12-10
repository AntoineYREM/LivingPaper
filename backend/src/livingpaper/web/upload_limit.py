"""For a page that receives a file (RefuseOversizedUploadAttribute in .NET). A request larger than the page accepts is never read
into a form: the visitor is sent back to the form, which says why (?refused=tooLarge). The rest of the upload is first read and
thrown away, never kept in memory nor on the disk, because a browser only shows the answer once it has sent its file. Nothing is
changed, so no token is needed for that."""

from starlette.responses import PlainTextResponse, RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

TOO_LARGE = "tooLarge"
# The most that is read to be thrown away. Beyond, it is not worth waiting: the connection is closed.
MAX_DISCARDED_BYTES = 1024 * 1024 * 1024


class UploadLimitMiddleware:
    def __init__(self, app: ASGIApp, limits: dict[str, int]) -> None:
        """limits: the largest request, in bytes, of each address that receives a file."""
        self.app = app
        self.limits = limits

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        limit = self.limits.get(scope.get("path", "")) if scope["type"] == "http" and scope.get("method") == "POST" else None
        if limit is None:
            await self.app(scope, receive, send)
            return
        length_header = dict(scope["headers"]).get(b"content-length")
        if length_header is None or not length_header.isdigit():
            # A browser always says how big its form is; without it the upload could be endless.
            await PlainTextResponse("Length Required", status_code=411)(scope, receive, send)
            return
        length = int(length_header)
        if length <= limit:
            await self.app(scope, receive, send)
            return
        if length <= MAX_DISCARDED_BYTES:
            more = True
            while more:
                message = await receive()
                more = message["type"] == "http.request" and message.get("more_body", False)
        await RedirectResponse(f"{scope['path']}?refused={TOO_LARGE}", status_code=302)(scope, receive, send)

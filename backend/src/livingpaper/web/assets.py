"""The files of wwwroot (style sheets, scripts, fonts, images) and the version in their address."""

import base64
import hashlib
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Receive, Scope, Send


class AssetVersions:
    """The address of a file with the version of its content, as asp-append-version writes it: the SHA-256 of the file in
    base64url. A browser that kept an old script asks for the new one as soon as it changes (PAPER-115)."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._known: dict[str, tuple[int, int, str]] = {}

    def url(self, path: str) -> str:
        file = (self.root / path).resolve()
        if not file.is_relative_to(self.root):
            raise ValueError(f"The asset {path} is outside {self.root}.")
        if not file.is_file():
            raise FileNotFoundError(f"The asset {path} does not exist in {self.root}.")
        # The version is computed again only when the file changed (its size or its time), so an edit is seen at once.
        status = file.stat()
        known = self._known.get(path)
        if known is None or known[:2] != (status.st_mtime_ns, status.st_size):
            digest = hashlib.sha256(file.read_bytes()).digest()
            known = (status.st_mtime_ns, status.st_size, base64.urlsafe_b64encode(digest).rstrip(b"=").decode())
            self._known[path] = known
        return f"/{path}?v={known[2]}"


class StaticFilesMiddleware:
    """Serves the files of wwwroot at the root of the site (/css/tokens.css), before the pages, as UseStaticFiles does in ASP.NET.
    Only addresses whose last segment has a dot are looked up; anything else goes on to the pages."""

    def __init__(self, app: ASGIApp, directory: Path) -> None:
        self.app = app
        self.files = StaticFiles(directory=directory)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD") and "." in scope["path"].rsplit("/", 1)[-1]:
            try:
                response = await self.files.get_response(self.files.get_path(scope), scope)
            except HTTPException as error:
                if error.status_code != 404:
                    raise
            else:
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

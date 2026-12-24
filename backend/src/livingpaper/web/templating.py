"""The Jinja2 templates of the pages.

Every template gets, without the page having to pass them:
- t: the texts in the language of the request, {{ t("key") }} and {{ t.plural("key", count) }};
- csrf_input(): the hidden field of a form (see csrf.py);
- asset(path): the address of a file of static/ with its version;
- the filters paris (a stored date, at the hour of Paris), day (a day of the costs) and money (an amount in dollars);
- drawn(book, character), cast_of(book), head_picture(name): what is drawn, and what a character says first (see drawings.py);
- app_version: the version shown in the footer;
- path, return_url and offered: for the running head (the page to mark, where the language switch goes back, the languages).
Autoescaping is on: a value is always written as text, never as HTML.
A variable the page forgot is an error, not an empty text."""

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from starlette.responses import Response

from livingpaper.web.assets import AssetVersions
from livingpaper.web.csrf import csrf_input
from livingpaper.web.dates import day_filter, paris_filter
from livingpaper.web.drawings import cast_of, drawn, head_picture
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.money import money_filter
from livingpaper.web.version import app_version
from livingpaper.web.visitor import reads_as_guest, trial_class

TEMPLATES_DIRECTORY = Path(__file__).parent / "templates"


class Templates:
    def __init__(self, directory: Path, assets: AssetVersions) -> None:
        self.env = Environment(
            loader=FileSystemLoader(directory),
            autoescape=select_autoescape(["html"], default_for_string=True),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.env.filters["paris"] = paris_filter
        self.env.filters["day"] = day_filter
        self.env.filters["money"] = money_filter
        self.env.globals["asset"] = assets.url
        self.env.globals["app_version"] = app_version()
        self._jinja = Jinja2Templates(env=self.env, context_processors=[self.context_for])

    @staticmethod
    def context_for(request: Request) -> dict[str, Any]:
        localizer = localizer_of(request)
        path = request.url.path
        query = request.url.query
        return {
            "t": localizer,
            "language": localizer.language,
            "drawn": lambda book, character: drawn(book, character, localizer.language),
            "cast_of": lambda book: cast_of(book, localizer.language),
            "head_picture": head_picture,
            "csrf_input": lambda: csrf_input(request),
            "path": path,
            # After a form was posted the address carries a handler (?handler=Add) that a plain visit cannot use: the page only.
            "return_url": f"{path}?{query}" if request.method == "GET" and query else path,
            "offered": request.app.state.offered_languages,
            "platform": request.app.state.settings.mode == "platform",
            "admin_signed_in": bool(getattr(request.state, "admin_signed_in", False)),
            "teacher_signed_in": bool(getattr(request.state, "teacher_signed_in", False)),
            "student_signed_in": getattr(request.state, "student", None) is not None,
            # Who only reads and chats, a visitor or a student: the page of a book hides from them what changes it.
            "guest": reads_as_guest(request),
            # A teacher trying a book for a class: the links between the pages of the book keep the class.
            "trial": trial_class(request),
            "trial_query": "" if trial_class(request) is None else f"class={request.state.trial.id}",
            "visitor": request.app.state.settings.mode == "platform"
            and not bool(getattr(request.state, "admin_signed_in", False))
            and getattr(request.state, "student", None) is None,
        }

    def response(self, request: Request, name: str, context: dict[str, Any] | None = None, status_code: int = 200) -> Response:
        return self._jinja.TemplateResponse(request, name, context or {}, status_code=status_code)

    def render_string(self, request: Request, source: str, **context: Any) -> str:
        return self.env.from_string(source).render({**self.context_for(request), **context})


def templates_of(request: Request) -> Templates:
    templates: Templates = request.app.state.templates
    return templates

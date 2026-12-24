"""The short message of what was just done ("Le Malade imaginaire was deleted."), carried from a form that worked to the page it
goes back to (POST, redirect, GET), so that reloading never repeats the change. It travels in a cookie that lives for one request
and is read once (TempData in .NET).

The cookie holds a kind from a fixed list and a title: nothing in it is ever written as HTML, and an unknown kind says nothing."""

import json
from base64 import urlsafe_b64decode, urlsafe_b64encode

from starlette.requests import Request
from starlette.responses import Response

from livingpaper.web.localization.localizer import Localizer

COOKIE_NAME = "lp_notice"

ADDED = "added"
REPLACED = "replaced"
DELETED = "deleted"
RETRIED = "retried"
INDEXING = "indexing"
CHARACTER_SAVED = "characterSaved"
TRANSLATED = "translated"
PICTURES_CHOSEN = "picturesChosen"
EXAMPLE_ADDED = "exampleAdded"
IMPORTED = "imported"
IMPORTED_REPLACED = "importedReplaced"
IMPORTED_WITHOUT_PASSAGES = "importedWithoutPassages"
EXAMPLE_ADDED_WITHOUT_PASSAGES = "exampleAddedWithoutPassages"


def set_notice(response: Response, kind: str, title: str) -> None:
    value = urlsafe_b64encode(json.dumps({"kind": kind, "title": title}).encode("utf-8")).decode("ascii")
    response.set_cookie(COOKIE_NAME, value, httponly=True, samesite="lax", path="/")


def forget_notice(request: Request, response: Response) -> None:
    """The page that showed the notice removes it, so a reload does not show it again."""
    if COOKIE_NAME in request.cookies:
        response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax")


def read_notice(request: Request, t: Localizer) -> str | None:
    """The sentence of the notice waiting for this visitor, or None. The page then calls forget_notice on its response."""
    value = request.cookies.get(COOKIE_NAME)
    if value is None:
        return None
    try:
        notice = json.loads(urlsafe_b64decode(value.encode("ascii")))
        kind, title = notice["kind"], notice["title"]
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(kind, str) or not isinstance(title, str):
        return None
    sentences = {
        ADDED: lambda: t("books.notice.added", title=title),
        REPLACED: lambda: t("books.notice.replaced", title=title),
        DELETED: lambda: t("books.notice.deleted", title=title),
        RETRIED: lambda: t("books.notice.retried", title=title),
        INDEXING: lambda: t("books.notice.indexing", title=title),
        CHARACTER_SAVED: lambda: t("books.notice.characterSaved", title=title),
        TRANSLATED: lambda: t("books.notice.translated", title=title),
        PICTURES_CHOSEN: lambda: t("books.notice.picturesChosen", title=title),
        EXAMPLE_ADDED: lambda: t("books.notice.exampleAdded", title=title),
        IMPORTED: lambda: t("books.notice.imported", title=title),
        IMPORTED_REPLACED: lambda: t("books.notice.importedReplaced", title=title),
        IMPORTED_WITHOUT_PASSAGES: lambda: t("books.notice.importedWithoutPassages", title=title),
        EXAMPLE_ADDED_WITHOUT_PASSAGES: lambda: t("books.notice.exampleAddedWithoutPassages", title=title),
    }
    sentence = sentences.get(kind)
    return sentence() if sentence else None


# The settings pages say what was done in a sentence with values (a name, the uses). The cookie holds the key of the sentence, from
# this list only, and its values, which are written as text.
SETTINGS_NOTICE = "lp_settings_notice"
PROVIDER_NOTICE = "lp_provider_notice"
PROVIDER_WARNING = "lp_provider_warning"
TEXT_NOTICES = frozenset(
    {
        "settings.notice.chosen",
        "settings.notice.none",
        "settings.notice.dropped",
        "settings.notice.droppedChosen",
        "settings.notice.keyReplaced",
        "settings.notice.deleted",
        "provider.notice.kept",
        "provider.notice.keptAndChosen",
        "provider.notice.removed",
        "settings.choose.embeddingRefused",
    }
)


def set_text_notice(response: Response, cookie: str, key: str, **values: str) -> None:
    value = urlsafe_b64encode(json.dumps({"key": key, "values": values}).encode("utf-8")).decode("ascii")
    response.set_cookie(cookie, value, httponly=True, samesite="lax", path="/")


def read_text_notice(request: Request, cookie: str, t: Localizer) -> str | None:
    """The sentence waiting in this cookie, or None. The page then calls forget_text_notice on its response."""
    value = request.cookies.get(cookie)
    if value is None:
        return None
    try:
        notice = json.loads(urlsafe_b64decode(value.encode("ascii")))
        key, values = notice["key"], notice["values"]
    except (ValueError, KeyError, TypeError):
        return None
    if key not in TEXT_NOTICES or not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
        return None
    return t(key, **values)


def forget_text_notice(request: Request, response: Response, cookie: str) -> None:
    if cookie in request.cookies:
        response.delete_cookie(cookie, path="/", httponly=True, samesite="lax")

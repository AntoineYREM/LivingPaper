"""The admin page of platform mode: the chat models of the public and of classes, the books offered, the 3 featured characters."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.application.settings import SettingsFileError
from livingpaper.domain.book import BookStatus
from livingpaper.domain.costs import priced
from livingpaper.domain.offer import FEATURED_COUNT, FeaturedCharacter
from livingpaper.domain.providers import ModelUse, fits
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.common import is_handler, library_of, llm_settings_of
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import offer_of

router = APIRouter()


@router.get("/admin/offer")
def admin_page(request: Request) -> Response:
    _platform_only(request)
    return _render(request, None)


@router.post("/admin/offer")
async def admin_post(request: Request, handler: str | None = None) -> Response:
    _platform_only(request)
    form = await request.form()
    offer = offer_of(request)
    t = localizer_of(request)
    if is_handler(handler, "Models"):
        public_id = _blank(form.get("publicModel"))
        class_id = _blank(form.get("classModel"))
        if not offer.choose_public_model(public_id) or not offer.choose_class_model(class_id):
            return _render(request, t("admin.error.model"))
        return RedirectResponse("/admin/offer", status_code=302)
    if is_handler(handler, "Offer"):
        book_id = str(form.get("id") or "")
        current = offer.current()
        public = form.get("public") == "1"
        classes = form.get("classes") == "1"
        if form.get("audience") == "public":
            public = book_id not in current.public_book_ids
            classes = book_id in current.class_book_ids
        elif form.get("audience") == "classes":
            public = book_id in current.public_book_ids
            classes = book_id not in current.class_book_ids
        elif form.get("public") is None and form.get("classes") is None:
            public = False
            classes = book_id in current.class_book_ids
        if not offer.offer(book_id, public=public, classes=classes):
            raise HTTPException(status_code=404)
        return RedirectResponse("/admin/offer", status_code=302)
    if is_handler(handler, "Starters"):
        if not offer.offer_starters():
            raise HTTPException(status_code=404)
        return RedirectResponse("/admin/offer", status_code=302)
    if is_handler(handler, "Feature"):
        featured: list[FeaturedCharacter] = []
        for slot in range(1, FEATURED_COUNT + 1):
            raw = str(form.get(f"featured{slot}") or form.get(f"featured-{slot}") or "")
            if ":" in raw:
                book_id, position_text = raw.split(":", 1)
            else:
                book_id = str(form.get(f"book{slot}") or "")
                position_text = str(form.get(f"character{slot}") or "")
            if not book_id or not position_text.isdigit():
                return _render(request, t("admin.error.featured"))
            featured.append(FeaturedCharacter(book_id, int(position_text)))
        if not offer.set_featured(featured):
            return _render(request, t("admin.error.featured"))
        return RedirectResponse("/admin/offer", status_code=302)
    raise HTTPException(status_code=400)


def _platform_only(request: Request) -> None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)


def _blank(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _render(request: Request, error: str | None) -> Response:
    offer = offer_of(request)
    current = offer.current()
    library = library_of(request)
    books: list[dict[str, Any]] = []
    characters: list[dict[str, Any]] = []
    for listing, is_example in ((library.list_examples(), True), (library.list(), False)):
        for book in listing.books:
            if book.status != BookStatus.DONE:
                continue
            books.append(
                {
                    "book": book,
                    "is_example": is_example,
                    "public": str(book.id) in current.public_book_ids,
                    "classes": str(book.id) in current.class_book_ids,
                }
            )
            if str(book.id) in current.public_book_ids:
                for character in sorted(book.characters, key=lambda item: item.position):
                    characters.append({"book": book, "character": character})
    models = []
    try:
        view = llm_settings_of(request).get()
        models = [
            model
            for model in view.models
            if fits(model.kind, model.context, ModelUse.CHAT)
            and not model.key_unreadable
            and priced(model.input_price, model.output_price)
        ]
    except SettingsFileError:
        models = []
    featured_values = list(current.featured) + [None] * FEATURED_COUNT
    return templates_of(request).response(
        request,
        "admin_offer.html",
        {
            "error": error,
            "starters": offer.starters_possible() and not offer.starters_offered(),
            "books": books,
            "characters": characters,
            "models": models,
            "public_model_id": current.public_model_id or "",
            "class_model_id": current.class_model_id or "",
            "featured": featured_values[:FEATURED_COUNT],
            "slots": range(1, FEATURED_COUNT + 1),
            "moderation_ready": bool(getattr(request.app.state.moderator, "ready", lambda: False)()),
        },
    )

"""The sheet of a character: what the analysis wrote (a short description, a personality profile)
and a form to change it. The chat always uses the texts saved here. The texts are validated on the server, and a form that is
refused is shown again with what was typed and the errors beside their fields. The sheet of an example is read only."""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.book_service import CharacterUpdateOutcome
from livingpaper.application.books import BookLookup
from livingpaper.domain.book import BookStatus, Character
from livingpaper.domain.character_validation import CharacterDraft, CharacterErrors
from livingpaper.domain.errors import FieldError
from livingpaper.domain.limits import CharacterLimits
from livingpaper.web.error_summary import ErrorSummary
from livingpaper.web.localization.localizer import Localizer
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import CHARACTER_SAVED, forget_notice, read_notice, set_notice
from livingpaper.web.pages.common import book_service_of, library_of, model_choices_of, parse_book_id
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import (
    is_student,
    is_visitor,
    open_talks,
    reads_as_guest,
    refuse_hidden_book,
    student_chat_available,
    visitor_chat_available,
)

router = APIRouter()

# The fields of the form, in the order they are read, with the id of their input and their longest text.
FIELDS = {
    "name": ("character-name", "character.name", CharacterLimits.NAME),
    "shortDescription": ("character-description", "character.shortDescription", CharacterLimits.SHORT_DESCRIPTION),
    "chatProfile": ("character-profile", "character.chatProfile", CharacterLimits.CHAT_PROFILE),
}


def find_character(request: Request, book_id: str, position: int) -> tuple[BookLookup, Character]:
    """The character of a book whose analysis is done, in the library or else among the examples; else the page of 404."""
    parsed = parse_book_id(book_id)
    refuse_hidden_book(request, parsed)
    found = library_of(request).find(parsed)
    character = None if found is None else next((c for c in found.book.characters if c.position == position), None)
    if found is None or character is None or found.book.status != BookStatus.DONE:
        raise HTTPException(status_code=404)
    return found, character


@router.get("/books/{book_id}/characters/{position:int}")
def character_page(request: Request, book_id: str, position: int) -> Response:
    found, character = find_character(request, book_id, position)
    typed = CharacterDraft(character.name, character.short_description, character.chat_profile)
    context = _context(request, found, character, typed)
    context["notice"] = read_notice(request, localizer_of(request))
    response = templates_of(request).response(request, "character.html", context)
    forget_notice(request, response)
    return response


@router.post("/books/{book_id}/characters/{position:int}")
async def character_post(request: Request, book_id: str, position: int) -> Response:
    found, character = find_character(request, book_id, position)
    if found.is_example or reads_as_guest(request):
        raise HTTPException(status_code=404)
    form = await request.form()

    def text(name: str) -> str | None:
        value = form.get(name)
        return value if isinstance(value, str) else None

    draft = CharacterDraft(text("name"), text("shortDescription"), text("chatProfile"))
    result = await run_in_threadpool(book_service_of(request).update_character, found.book.id, position, draft)
    if result.outcome == CharacterUpdateOutcome.SAVED and result.character is not None:
        response = RedirectResponse(f"/books/{found.book.id}/characters/{position}", status_code=302)
        set_notice(response, CHARACTER_SAVED, result.character.name)
        return response
    if result.outcome != CharacterUpdateOutcome.INVALID:
        raise HTTPException(status_code=404)
    context = _context(request, found, character, draft, result.errors)
    return templates_of(request).response(request, "character.html", context)


def _context(
    request: Request, found: BookLookup, character: Character, typed: CharacterDraft, errors: list[FieldError] | None = None
) -> dict[str, Any]:
    t = localizer_of(request)
    ordered = sorted(errors or [], key=lambda error: list(FIELDS).index(error.field) if error.field in FIELDS else len(FIELDS))
    field_errors = {error.field: t("character.error.prefix", message=_describe(t, error)) for error in ordered}
    summary = None
    if ordered:
        messages = [
            t("form.error.item", field=t(FIELDS[e.field][1]), message=_describe(t, e)) for e in ordered if e.field in FIELDS
        ]
        summary = ErrorSummary(t("character.summary.notSaved"), messages, FIELDS[ordered[0].field][0])
    return {
        "book": found.book,
        "character": character,
        "is_example": found.is_example,
        "talk": open_talks(request, found.book.id).get(character.position),
        "chat_available": (
            student_chat_available(request)
            if is_student(request)
            else visitor_chat_available(request)
            if is_visitor(request)
            else model_choices_of(request).chat_available()
        ),
        "paragraphs": [line.strip() for line in character.chat_profile.split("\n") if line.strip()],
        "typed": typed,
        "field_errors": field_errors,
        "summary": summary,
        "fields": FIELDS,
        "notice": None,
    }


def _describe(t: Localizer, error: FieldError) -> str:
    if error.code == CharacterErrors.REQUIRED:
        return t("character.error.required")
    if error.code == CharacterErrors.TOO_LONG:
        return t("character.error.too_long", max=FIELDS[error.field][2] if error.field in FIELDS else 0)
    if error.code == CharacterErrors.TAKEN:
        return t("character.error.taken")
    return t("character.error.invalid_characters")

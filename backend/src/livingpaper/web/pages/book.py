"""The page of a book: its summary and its characters once the analysis is done, its progress (refreshed by itself) while it runs,
and what went wrong, with Retry, when it failed. An example opens here too, read only, with the way to copy it into the library.
The progress is also served alone (?handler=Progress), for the page to refresh it while the analysis runs; so are the passages of a
book done (?handler=Passages), while they are turned into vectors."""

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse, Response

from livingpaper.application.book_translator import BookTranslator, TranslationOutcome
from livingpaper.application.books import BookLookup
from livingpaper.application.scenery_chooser import SceneryChooser, SceneryOutcome, needs_scenery
from livingpaper.application.settings import SettingsFileError
from livingpaper.domain.book import Book, BookId, BookStatus
from livingpaper.web.book_presenter import PassagesPanel
from livingpaper.web.localization.languages import LanguageInfo
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.page_notice import INDEXING, PICTURES_CHOSEN, RETRIED, TRANSLATED, forget_notice, read_notice, set_notice
from livingpaper.web.pages.common import (
    book_service_of,
    is_handler,
    library_of,
    llm_settings_of,
    model_choices_of,
    parse_book_id,
    presenter_of,
)
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import (
    guest_chat_available,
    open_talks,
    reads_as_guest,
    refuse_hidden_book,
)

router = APIRouter()


@router.get("/books/{book_id}")
def book_page(request: Request, book_id: str, handler: str | None = None) -> Response:
    parsed = parse_book_id(book_id)
    refuse_hidden_book(request, parsed)
    found = library_of(request).find(parsed)
    if found is None:
        raise HTTPException(status_code=404)
    book = found.book
    if is_handler(handler, "Progress"):
        panel = presenter_of(request).progress(book, with_passages=_with_passages(request))
        return templates_of(request).response(request, "partials/book_progress.html", {"panel": panel})
    if is_handler(handler, "Passages"):
        passages = _passages(request, book, found.is_example)
        if passages is None or reads_as_guest(request):
            raise HTTPException(status_code=404)
        return templates_of(request).response(request, "partials/book_passages.html", {"passages": passages})
    return _page(request, found)


def _page(request: Request, found: BookLookup, error: str | None = None) -> Response:
    book = found.book
    presenter = presenter_of(request)
    is_done = book.status == BookStatus.DONE
    panel = None if is_done else presenter.progress(book, with_passages=_with_passages(request))
    passages = _passages(request, book, found.is_example)

    context = {
        "book": book,
        "row": presenter.describe(book),
        "panel": panel,
        "passages": passages,
        "is_example": found.is_example,
        "is_done": is_done,
        "characters": sorted(book.characters, key=lambda character: character.position),
        "facts": presenter.facts(book) if is_done else [],
        "talks": open_talks(request, book.id),
        "chat_available": is_done
        and (guest_chat_available(request, book.id) if reads_as_guest(request) else model_choices_of(request).chat_available()),
        "export": None if reads_as_guest(request) else (book_service_of(request).describe_export(book.id) if is_done else None),
        "error": error,
        "translate_into": _missing_languages(request, found),
        "can_choose_pictures": _may_ask_the_model(request, found) and needs_scenery(book),
        "notice": read_notice(request, localizer_of(request)),
    }
    response = templates_of(request).response(request, "book.html", context)
    forget_notice(request, response)
    return response


@router.post("/books/{book_id}")
async def book_post(request: Request, book_id: str, handler: str | None = None) -> Response:
    """Retry the analysis of the book, or ask for the vectors of its passages (of an example too). An example is never analyzed."""
    parsed = parse_book_id(book_id)
    refuse_hidden_book(request, parsed)
    if reads_as_guest(request):
        raise HTTPException(status_code=404)
    service = book_service_of(request)
    if is_handler(handler, "Reindex"):
        found = library_of(request).find(parsed)
        if found is None:
            raise HTTPException(status_code=404)
        response = RedirectResponse(f"/books/{parsed}", status_code=302)
        # The state may have changed since the page was shown (two clicks, another tab): the page then just shows what it is.
        if await run_in_threadpool(service.reindex, parsed):
            set_notice(response, INDEXING, found.book.title)
        return response
    if is_handler(handler, "Translate"):
        return await _translate(request, parsed)
    if is_handler(handler, "Pictures"):
        return await _choose_pictures(request, parsed)
    if not is_handler(handler, "Retry"):
        raise HTTPException(status_code=400)
    if not await run_in_threadpool(service.retry, parsed):
        raise HTTPException(status_code=404)
    retried = service.books.get(parsed)
    response = RedirectResponse(f"/books/{parsed}", status_code=302)
    set_notice(response, RETRIED, retried.title if retried is not None else "")
    return response


def _missing_languages(request: Request, found: BookLookup) -> list[LanguageInfo]:
    """The languages of the site the texts of the book are not in yet, for the person who can have them translated."""
    if not _may_ask_the_model(request, found):
        return []
    return [item for item in request.app.state.offered_languages.languages if not found.book.is_told_in(item.code)]


def _may_ask_the_model(request: Request, found: BookLookup) -> bool:
    """A finished book of the library, seen by the person whose model it is."""
    if found.is_example or found.book.status != BookStatus.DONE or reads_as_guest(request):
        return False
    return model_choices_of(request).analysis_enabled()


async def _choose_pictures(request: Request, book_id: BookId) -> Response:
    found = library_of(request).find(book_id)
    if found is None or found.is_example or found.book.status != BookStatus.DONE:
        raise HTTPException(status_code=404)
    state = request.app.state
    chooser = SceneryChooser(book_service_of(request), llm_settings_of(request), state.chat_models, state.prompts, state.drawing)
    outcome = await chooser.choose(found.book)
    if outcome == SceneryOutcome.DONE:
        response = RedirectResponse(f"/books/{book_id}", status_code=302)
        set_notice(response, PICTURES_CHOSEN, found.book.title)
        return response
    t = localizer_of(request)
    messages = {
        SceneryOutcome.BUSY: t("book.pictures.busy"),
        SceneryOutcome.NO_MODEL: t("book.translate.noModel"),
    }
    return _page(request, found, messages.get(outcome) or t("book.pictures.failed"))


async def _translate(request: Request, book_id: BookId) -> Response:
    found = library_of(request).find(book_id)
    language = request.app.state.offered_languages.find(str((await request.form()).get("language") or ""))
    if found is None or found.is_example or found.book.status != BookStatus.DONE or language is None:
        raise HTTPException(status_code=404)
    state = request.app.state
    translator = BookTranslator(
        book_service_of(request), llm_settings_of(request), state.chat_models, state.prompts, state.translating
    )
    outcome = await translator.translate(found.book, language.code, language.native_name)
    if outcome == TranslationOutcome.DONE:
        response = RedirectResponse(f"/books/{book_id}", status_code=302)
        set_notice(response, TRANSLATED, found.book.title)
        return response
    t = localizer_of(request)
    messages = {
        TranslationOutcome.BUSY: t("book.translate.busy"),
        TranslationOutcome.NO_MODEL: t("book.translate.noModel"),
    }
    return _page(request, found, messages.get(outcome) or t("book.translate.failed"))


def _with_passages(request: Request) -> bool:
    """The analysis ends by keeping the passages: a model for vectorization is chosen and the index can be used here."""
    try:
        return request.app.state.passages.check() is None and llm_settings_of(request).embedding_provider() is not None
    except SettingsFileError:
        # The settings page says what is wrong with the file; this page does not repeat it.
        return False


def _passages(request: Request, book: Book, is_example: bool) -> PassagesPanel | None:
    service = book_service_of(request)
    view = service.describe_example_passages(book) if is_example else service.describe_passages(book)
    return None if view is None else presenter_of(request).passages(book, view)

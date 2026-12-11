"""What the pages share: the services of the application, and the presenter in the language of the request."""

from fastapi import HTTPException, Request

from livingpaper.application.book_service import BookService
from livingpaper.application.library import Library
from livingpaper.application.model_choices import ModelChoices
from livingpaper.application.settings_service import SettingsService
from livingpaper.domain.book import BookId
from livingpaper.web.book_presenter import BookPresenter
from livingpaper.web.localization.middleware import localizer_of


def library_of(request: Request) -> Library:
    library: Library = request.app.state.library
    return library


def model_choices_of(request: Request) -> ModelChoices:
    choices: ModelChoices = request.app.state.model_choices
    return choices


def presenter_of(request: Request) -> BookPresenter:
    return BookPresenter(library_of(request), localizer_of(request))


def parse_book_id(text: str | None) -> BookId:
    """An address that cannot be the id of a book leads nowhere: the page of 404."""
    book_id = BookId.try_parse(text)
    if book_id is None:
        raise HTTPException(status_code=404)
    return book_id


def is_handler(handler: str | None, name: str) -> bool:
    """?handler=List names a part of a page served alone (the addresses of the first version); the case does not matter."""
    return handler is not None and handler.lower() == name.lower()


def llm_settings_of(request: Request) -> SettingsService:
    settings: SettingsService = request.app.state.llm_settings
    return settings


def book_service_of(request: Request) -> BookService:
    service: BookService = request.app.state.book_service
    return service

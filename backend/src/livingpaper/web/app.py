"""The composition root: the only place where the parts of the application are wired together (Program.cs in .NET)."""

import logging

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from livingpaper.application.book_service import BookService
from livingpaper.application.connection_tester import LlmConnectionTester
from livingpaper.application.library import Library, NoAnalysisQueue
from livingpaper.application.model_choices import SettingsModelChoices
from livingpaper.application.prompts import PromptFileError
from livingpaper.application.settings_service import SettingsService
from livingpaper.infrastructure.book_text_extractor import FileBookTextExtractor
from livingpaper.infrastructure.fernet_secret_protector import FernetSecretProtector
from livingpaper.infrastructure.langchain_models import LangChainChatModelFactory, LangChainEmbeddingModelFactory
from livingpaper.infrastructure.model_catalog import OpenAiCompatibleModelCatalog
from livingpaper.persistence.book_address_migration import migrate_book_addresses
from livingpaper.persistence.file_book_text_store import FileBookTextStore
from livingpaper.persistence.json_book_repository import JsonBookRepository
from livingpaper.persistence.json_example_catalog import JsonExampleCatalog
from livingpaper.persistence.json_settings_repository import JsonSettingsRepository
from livingpaper.persistence.prompt_file import FilePromptProvider, ensure_prompt_file
from livingpaper.web.assets import AssetVersions, StaticFilesMiddleware
from livingpaper.web.canonical import CanonicalAddressMiddleware
from livingpaper.web.config import Settings, load_settings
from livingpaper.web.csrf import CsrfCookieMiddleware, ExpiredFormError, verify_csrf
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.languages import OfferedLanguages
from livingpaper.web.localization.middleware import LanguageMiddleware
from livingpaper.web.pages import add, book, design, errors, examples, language, library, provider
from livingpaper.web.pages import settings as settings_page
from livingpaper.web.templating import TEMPLATES_DIRECTORY, Templates
from livingpaper.web.upload_limit import UploadLimitMiddleware
from livingpaper.web.version import app_version

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()

    # An unknown language in LANGUAGES or an invalid translation file stops the application here, with its name.
    offered = OfferedLanguages.parse(settings.languages)
    catalog = TranslationCatalog.load(settings.translations_directory)
    assets = AssetVersions(settings.static_directory)

    # No generated API documentation: the application is a web site, not a public API.
    app = FastAPI(
        title="LivingPaper",
        version=app_version(),
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(verify_csrf)],
        # In development an unexpected error shows its details (the page of the framework); elsewhere, the error page.
        debug=settings.environment == "development",
    )
    app.state.settings = settings
    app.state.offered_languages = offered
    app.state.assets = assets
    app.state.templates = Templates(TEMPLATES_DIRECTORY, assets)
    app.state.prompts = FilePromptProvider(settings.data_directory)

    try:
        ensure_prompt_file(settings.data_directory, settings.default_prompts_file)
    except PromptFileError as error:
        # The application starts anyway so the pages can be reached; the same error is raised, with the same message, each time a
        # prompt is used. The file is never overwritten. The message holds no prompt text.
        logger.error("The prompts file cannot be used: %s", error)

    books_directory = settings.data_directory / "books"
    example_catalog = JsonExampleCatalog(settings.examples_directory)
    _load_examples(example_catalog)
    # 0.3.0: a book of the library that still has an address of 32 characters gets the slug of its title.
    for old, new in migrate_book_addresses(
        books_directory, settings.data_directory / "uploads", [str(example.id) for example in example_catalog.list().books]
    ):
        logger.info("The address of a book changed from %s to %s.", old, new)
    # The analysis comes with PAPER-122 (its queue).
    books = JsonBookRepository(books_directory)
    queue = NoAnalysisQueue()
    app.state.library = Library(books, example_catalog, queue)
    texts = FileBookTextStore(settings.data_directory / "uploads")
    app.state.book_service = BookService(books, texts, FileBookTextExtractor(), example_catalog, queue)
    # The keys of the providers are encrypted with a key of their own, in data/keys (Data Protection in .NET).
    repository = JsonSettingsRepository(settings.data_directory, FernetSecretProtector(settings.data_directory / "keys"))
    tester = LlmConnectionTester(LangChainChatModelFactory(), LangChainEmbeddingModelFactory(), app.state.prompts)
    app.state.llm_settings = SettingsService(repository, tester, OpenAiCompatibleModelCatalog())
    app.state.model_choices = SettingsModelChoices(app.state.llm_settings)

    for page in (library, add, examples, book, language, design, settings_page, provider):
        app.include_router(page.router)

    app.add_exception_handler(HTTPException, errors.http_error)
    app.add_exception_handler(RequestValidationError, errors.invalid_request)
    app.add_exception_handler(ExpiredFormError, errors.expired_form)
    if settings.environment != "development":
        app.add_exception_handler(Exception, errors.unexpected_error)

    # The last one added runs first: canonical address, then the files of wwwroot, then the token and the language of the request.
    app.add_middleware(LanguageMiddleware, offered=offered, catalog=catalog)
    app.add_middleware(CsrfCookieMiddleware)
    app.add_middleware(UploadLimitMiddleware, limits={"/add": add.MAX_REQUEST_BYTES})
    app.add_middleware(StaticFilesMiddleware, directory=settings.static_directory)
    app.add_middleware(CanonicalAddressMiddleware)
    return app


def _load_examples(catalog: JsonExampleCatalog) -> None:
    """The examples are read at start, like the prompts: one that is not valid is ignored with a warning, the others stay. Only
    the name of the file and the reason are logged, never its content."""
    listing = catalog.list()
    for ignored in listing.unreadable:
        logger.warning("The example %s is ignored: %s.", ignored.storage_name, ignored.reason)
    logger.info("%d examples are offered.", len(listing.books))

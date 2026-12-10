"""The composition root: the only place where the parts of the application are wired together (Program.cs in .NET)."""

import logging

from fastapi import Depends, FastAPI, Request
from fastapi.responses import PlainTextResponse
from starlette.responses import Response

from livingpaper.application.prompts import PromptFileError
from livingpaper.persistence.prompt_file import FilePromptProvider, ensure_prompt_file
from livingpaper.web.assets import AssetVersions, StaticFilesMiddleware
from livingpaper.web.canonical import CanonicalAddressMiddleware
from livingpaper.web.config import Settings, load_settings
from livingpaper.web.csrf import CsrfCookieMiddleware, ExpiredFormError, verify_csrf
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.languages import OfferedLanguages
from livingpaper.web.localization.middleware import LanguageMiddleware, localizer_of
from livingpaper.web.templating import TEMPLATES_DIRECTORY, Templates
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

    app.add_exception_handler(ExpiredFormError, _expired_form)

    # The last one added runs first: canonical address, then the files of wwwroot, then the token and the language of the request.
    app.add_middleware(LanguageMiddleware, offered=offered, catalog=catalog)
    app.add_middleware(CsrfCookieMiddleware)
    app.add_middleware(StaticFilesMiddleware, directory=settings.static_directory)
    app.add_middleware(CanonicalAddressMiddleware)
    return app


async def _expired_form(request: Request, error: Exception) -> Response:
    # The page that explains it comes with the layout (PAPER-119).
    return PlainTextResponse(localizer_of(request)("error.expired.title"), status_code=400)

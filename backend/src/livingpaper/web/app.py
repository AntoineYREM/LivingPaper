"""The composition root: the only place where the parts of the application are wired together."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from langgraph.checkpoint.base import BaseCheckpointSaver
from starlette.exceptions import HTTPException

from livingpaper.application.alerts import AlertService
from livingpaper.application.analysis_options import read_analysis_options
from livingpaper.application.book_analyzer import BookAnalyzer
from livingpaper.application.book_indexer import BookIndexer
from livingpaper.application.book_service import BookService
from livingpaper.application.budgets import BudgetService
from livingpaper.application.character_chat import CharacterChat
from livingpaper.application.chat_models import ChatModel, EmbeddingModel
from livingpaper.application.chat_options import read_rag_options
from livingpaper.application.classes import ClassChat, ClassService
from livingpaper.application.clock import SystemClock
from livingpaper.application.connection_tester import LlmConnectionTester
from livingpaper.application.conversations import ConversationService
from livingpaper.application.library import Library
from livingpaper.application.mail import EmailSender, OffMailer
from livingpaper.application.mail_service import MailService
from livingpaper.application.model_choices import SettingsModelChoices
from livingpaper.application.passage_retriever import PassageRetriever
from livingpaper.application.platform_offer import LibraryOfferBooks, OfferService
from livingpaper.application.prompts import PromptFileError
from livingpaper.application.reranking import openrouter_key
from livingpaper.application.settings import SettingsFileError
from livingpaper.application.settings_service import SettingsService
from livingpaper.application.students import StudentService
from livingpaper.application.summaries import SummaryService
from livingpaper.application.tracing import NoTracing, Tracing
from livingpaper.domain.providers import LlmProvider
from livingpaper.infrastructure.argon2_passwords import Argon2Passwords
from livingpaper.infrastructure.book_text_extractor import FileBookTextExtractor
from livingpaper.infrastructure.cloudflare_turnstile import CloudflareTurnstile
from livingpaper.infrastructure.fernet_secret_protector import FernetSecretProtector
from livingpaper.infrastructure.hmac_ip import HmacIpHasher
from livingpaper.infrastructure.langchain_models import (
    LangChainChatModelFactory,
    LangChainEmbeddingModelFactory,
    close_http_clients,
)
from livingpaper.infrastructure.langfuse_tracing import LangfuseTracing, read_langfuse_options
from livingpaper.infrastructure.model_catalog import OpenAiCompatibleModelCatalog
from livingpaper.infrastructure.openai_moderation import OpenAiModeration
from livingpaper.infrastructure.openrouter_decisions import OpenRouterReranker
from livingpaper.infrastructure.smtp_mail import SmtpMailer, read_smtp_options
from livingpaper.persistence.analysis_checkpoints import SqliteAnalysisSteps, open_checkpointer
from livingpaper.persistence.book_address_migration import migrate_book_addresses
from livingpaper.persistence.database import database_url, describe, migrate, open_engine, open_sessions
from livingpaper.persistence.file_book_text_store import FileBookTextStore
from livingpaper.persistence.json_book_archive import JsonBookArchive
from livingpaper.persistence.json_book_repository import JsonBookRepository
from livingpaper.persistence.json_example_catalog import JsonExampleCatalog
from livingpaper.persistence.json_settings_repository import JsonSettingsRepository
from livingpaper.persistence.prompt_file import FilePromptProvider, ensure_prompt_file
from livingpaper.persistence.sql_admin_store import SqlAdminStore
from livingpaper.persistence.sql_alert_store import SqlAlertStore
from livingpaper.persistence.sql_class_store import SqlClassStore
from livingpaper.persistence.sql_conversation_store import SqlConversationStore
from livingpaper.persistence.sql_cost_store import SqlCostStore
from livingpaper.persistence.sql_link_tokens import SqlLinkTokens
from livingpaper.persistence.sql_offer_store import SqlOfferStore
from livingpaper.persistence.sql_old_rows import forget_old_rows
from livingpaper.persistence.sql_student_store import SqlStudentStore
from livingpaper.persistence.sql_teacher_store import SqlTeacherStore
from livingpaper.persistence.sqlite_passage_index import FILE_NAME as PASSAGES_FILE_NAME
from livingpaper.persistence.sqlite_passage_index import SqlitePassageIndex
from livingpaper.web.admin_guard import AdminGuardMiddleware
from livingpaper.web.analysis_worker import AnalysisWorker
from livingpaper.web.assets import AssetVersions, StaticFilesMiddleware
from livingpaper.web.canonical import CanonicalAddressMiddleware
from livingpaper.web.config import Settings, environment_variables, load_settings
from livingpaper.web.csrf import CsrfCookieMiddleware, ExpiredFormError, verify_csrf
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.languages import OfferedLanguages
from livingpaper.web.localization.middleware import LanguageMiddleware
from livingpaper.web.mail_texts import CatalogMailTexts
from livingpaper.web.pages import (
    add,
    admin_alerts,
    admin_budgets,
    admin_conversations,
    admin_dashboard,
    admin_offer,
    admin_teachers,
    book,
    character,
    chat,
    design,
    errors,
    examples,
    import_page,
    language,
    library,
    password_link,
    privacy,
    provider,
    sign_in,
    student,
    teacher_dashboard,
    teacher_home,
    teacher_request,
    teacher_sign_in,
)
from livingpaper.web.pages import settings as settings_page
from livingpaper.web.security_headers import SecurityHeadersMiddleware
from livingpaper.web.templating import TEMPLATES_DIRECTORY, Templates
from livingpaper.web.upload_limit import UploadLimitMiddleware
from livingpaper.web.version import app_version
from livingpaper.web.visitor_id import VisitorIdMiddleware

logger = logging.getLogger(__name__)
# One hash for the whole process: a missing e-mail then takes as long as a wrong password, without hashing at each start.
_DUMMY_PASSWORD_HASH = Argon2Passwords().hash("not-the-admin-password")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    if settings.mode not in {"personal", "platform"}:
        raise ValueError("MODE must be personal or platform.")
    # A value of ANALYSIS_PAGES_PER_PART or ANALYSIS_PARALLEL_CALLS that cannot be used stops the application here, with its name.
    variables = environment_variables()
    analysis_options = read_analysis_options(variables)
    # The same for RAG_QUERY_MODE and RAG_PASSAGES, the search of passages in the chat.
    rag_options = read_rag_options(variables)
    # And for the LANGFUSE_* variables: the traces are sent only when both keys are set (docs/langfuse.md).
    langfuse = read_langfuse_options(variables)
    tracing: Tracing = LangfuseTracing(langfuse) if langfuse is not None else NoTracing()
    # A DATABASE_URL that is not an address stops the application here; the database is reached at start (_run_analyses).
    database = database_url(settings.database_url, settings.data_directory)
    if langfuse is not None:
        # The address only: never a key. Sending the prompts and replies (the text of the books and the chats) is a warning.
        if langfuse.capture_content:
            logger.warning("Langfuse tracing is on (%s), with the prompts and replies.", langfuse.base_url)
        else:
            logger.info("Langfuse tracing is on (%s), without the prompts and replies.", langfuse.base_url)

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
        lifespan=_run_analyses,
    )
    app.state.settings = settings
    app.state.tracing = tracing
    app.state.database = open_engine(database)
    logger.info("The database is %s.", describe(database))
    secrets = FernetSecretProtector(settings.data_directory / "keys")
    app.state.secrets = secrets
    app.state.admin_store = SqlAdminStore(open_sessions(app.state.database), secrets)
    app.state.teachers = SqlTeacherStore(open_sessions(app.state.database))
    app.state.offer_store = SqlOfferStore(open_sessions(app.state.database))
    app.state.cost_store = SqlCostStore(open_sessions(app.state.database))
    app.state.ip_hasher = HmacIpHasher(settings.data_directory / "keys")
    site_key = (settings.turnstile_site_key or "").strip()
    secret_key = (settings.turnstile_secret_key or "").strip()
    app.state.turnstile = CloudflareTurnstile(secret_key) if site_key and secret_key else None
    app.state.passwords = Argon2Passwords()
    app.state.dummy_password_hash = _DUMMY_PASSWORD_HASH
    app.state.clock = SystemClock()
    app.state.conversations = ConversationService(SqlConversationStore(open_sessions(app.state.database)), _AppClock(app))
    app.state.alerts = AlertService(SqlAlertStore(open_sessions(app.state.database)), _AppClock(app))
    app.state.budgets = BudgetService(app.state.cost_store, app.state.clock)
    smtp = read_smtp_options(variables) if settings.mode == "platform" else None
    mailer: EmailSender
    public_url = ""
    if smtp is not None:
        mailer = SmtpMailer(smtp)
        public_url = smtp.public_url
        logger.info("E-mails are on (%s).", smtp.host)
    else:
        mailer = OffMailer()
        if settings.mode == "platform":
            logger.info("E-mails are off.")
    app.state.mail = MailService(
        mailer,
        SqlLinkTokens(open_sessions(app.state.database)),
        CatalogMailTexts(catalog),
        app.state.clock,
        public_url,
    )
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
    books = JsonBookRepository(books_directory)
    # The books are analyzed in the background, one at a time; the worker starts with the application (_run_analyses).
    queue = AnalysisWorker()
    app.state.analysis_worker = queue
    # The passages of the books and their vectors (data/rag.db, made at the first save only).
    passages = SqlitePassageIndex(settings.data_directory / PASSAGES_FILE_NAME)
    app.state.passages = passages
    app.state.library = Library(books, example_catalog, queue, passages=passages)
    texts = FileBookTextStore(settings.data_directory / "uploads")
    steps = SqliteAnalysisSteps(settings.data_directory)
    indexer = BookIndexer(passages, _ChosenEmbeddingModel(app), _EmbeddingModels(app))
    app.state.book_service = BookService(
        books,
        texts,
        FileBookTextExtractor(),
        example_catalog,
        queue,
        steps,
        passages=passages,
        indexer=indexer,
        archive=JsonBookArchive(),
    )
    # The keys of the providers are encrypted with a key of their own, in data/keys (Data Protection in .NET).
    repository = JsonSettingsRepository(settings.data_directory, secrets)
    chat_models = LangChainChatModelFactory()
    embedding_models = LangChainEmbeddingModelFactory()
    tester = LlmConnectionTester(chat_models, embedding_models, app.state.prompts, tracing=tracing)
    app.state.llm_settings = SettingsService(repository, tester, OpenAiCompatibleModelCatalog())
    app.state.model_choices = SettingsModelChoices(app.state.llm_settings)
    app.state.platform_offer = OfferService(app.state.offer_store, LibraryOfferBooks(app.state.library), app.state.llm_settings)

    def analyzer(checkpointer: BaseCheckpointSaver[Any]) -> BookAnalyzer:
        return BookAnalyzer(
            books,
            texts,
            app.state.llm_settings,
            app.state.chat_models,
            app.state.prompts,
            checkpointer,
            analysis_options,
            passages=passages,
            indexer=indexer,
            tracing=tracing,
        )

    # Replaced in the tests by fake models, which never call a real provider.
    app.state.chat_models = chat_models
    app.state.embedding_models = embedding_models
    app.state.make_analyzer = analyzer
    # The books being translated (application/book_translator.py).
    app.state.translating = set()
    # The books whose pictures are being chosen (application/scenery_chooser.py).
    app.state.drawing = set()

    def character_chat(visitor: bool = False, student: bool = False) -> CharacterChat:
        # Made for each message with the settings, models and prompts of the moment (the tests replace them).
        settings_now = app.state.llm_settings
        if student:
            chat_settings: Any = _ClassChatSettings(app)
        elif visitor:
            chat_settings = _PublicChatSettings(app)
        else:
            chat_settings = settings_now
        retriever = PassageRetriever(
            passages,
            settings_now,
            app.state.embedding_models,
            app.state.chat_models,
            app.state.prompts,
            rag_options,
            app.state.reranker,
        )
        return CharacterChat(chat_settings, app.state.chat_models, app.state.prompts, retriever, rag_options, tracing)

    app.state.make_character_chat = character_chat
    # RAG_RERANK=jev: uses the OpenRouter provider of the settings page; without one, the passages are those of the search.
    app.state.reranker = OpenRouterReranker(lambda: _openrouter_key(app))
    app.state.rerank = rag_options.rerank
    app.state.moderator = OpenAiModeration(lambda: _openai_key(app))
    app.state.class_store = SqlClassStore(open_sessions(app.state.database))
    app.state.classes = ClassService(app.state.class_store, app.state.platform_offer, app.state.budgets, _AppClock(app))
    app.state.class_chat = ClassChat(
        app.state.class_store,
        app.state.teachers,
        app.state.platform_offer,
        app.state.budgets,
        _AppModerator(app),
        _AppClock(app),
    )
    app.state.student_store = SqlStudentStore(open_sessions(app.state.database))
    app.state.students = StudentService(
        app.state.student_store,
        app.state.class_store,
        app.state.conversations,
        _AppClock(app),
        app.state.budgets,
    )
    app.state.summaries = SummaryService(
        app.state.conversations,
        app.state.class_store,
        app.state.student_store,
        app.state.platform_offer,
        app.state.budgets,
        app.state.prompts,
        _AppChatModels(app),
        app.state.llm_settings,
        _AppClock(app),
    )

    for page in (
        library,
        add,
        import_page,
        examples,
        book,
        character,
        chat,
        language,
        design,
        settings_page,
        provider,
        sign_in,
        admin_dashboard,
        admin_offer,
        admin_budgets,
        admin_conversations,
        admin_alerts,
        admin_teachers,
        teacher_request,
        teacher_sign_in,
        teacher_home,
        teacher_dashboard,
        student,
        password_link,
        privacy,
    ):
        app.include_router(page.router)

    app.add_exception_handler(HTTPException, errors.http_error)
    app.add_exception_handler(RequestValidationError, errors.invalid_request)
    app.add_exception_handler(ExpiredFormError, errors.expired_form)
    if settings.environment != "development":
        app.add_exception_handler(Exception, errors.unexpected_error)

    # The last one added runs first: canonical address, then the files of static/, then the token and the language of the request.
    app.add_middleware(LanguageMiddleware, offered=offered, catalog=catalog)
    app.add_middleware(CsrfCookieMiddleware)
    app.add_middleware(UploadLimitMiddleware, limits={"/add": add.MAX_REQUEST_BYTES, "/import": import_page.MAX_REQUEST_BYTES})
    app.add_middleware(StaticFilesMiddleware, directory=settings.static_directory)
    app.add_middleware(CanonicalAddressMiddleware)
    app.add_middleware(VisitorIdMiddleware)
    app.add_middleware(AdminGuardMiddleware)
    # Outermost: every answer, even a redirect or a file, carries the headers.
    app.add_middleware(SecurityHeadersMiddleware)
    return app


@contextlib.asynccontextmanager
async def _run_analyses(app: FastAPI) -> AsyncIterator[None]:
    """Brings the database to the last migration, opens what the analyses keep between their steps (data/analysis.db), finds
    again what a restart cut, then serves the queue until the application stops. A book being analyzed then stays "running", and
    is interrupted at the next start. A database that cannot be reached or migrated stops the start."""
    settings: Settings = app.state.settings
    await asyncio.to_thread(migrate, app.state.database)
    await asyncio.to_thread(_forget_old_data, app)
    purge = asyncio.create_task(_forget_old_data_daily(app))
    async with open_checkpointer(settings.data_directory) as checkpointer:
        analyzer: BookAnalyzer = app.state.make_analyzer(checkpointer)
        worker: AnalysisWorker = app.state.analysis_worker
        service: BookService = app.state.book_service
        serving = asyncio.create_task(
            worker.run(
                analyzer.analyze,
                service.recover,
                service.index,
                check=service.check_vectors,
                index_example=service.index_example,
            )
        )
        try:
            yield
        finally:
            serving.cancel()
            purge.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await serving
            with contextlib.suppress(asyncio.CancelledError):
                await purge
            # The connections to the providers, shared by the models of this loop.
            await close_http_clients()
            app.state.database.dispose()
            if isinstance(app.state.tracing, LangfuseTracing):
                # The traces still waiting are sent before the application stops.
                app.state.tracing.shutdown()


class _AppModerator:
    """The moderator of the application, read at each call so the tests can replace app.state.moderator."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def ready(self) -> bool:
        ready = getattr(self.app.state.moderator, "ready", None)
        return bool(ready()) if callable(ready) else False


class _AppClock:
    """The clock of the application, read at each call so the tests can replace app.state.clock."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def now(self) -> Any:
        return self.app.state.clock.now()


def _forget_old_data(app: FastAPI) -> None:
    """What the privacy page promises to delete: students and their conversations after a year, addresses after 30 days."""
    app.state.students.purge()
    app.state.budgets.clock = app.state.clock
    app.state.budgets.forget_old_ips()
    forget_old_rows(open_sessions(app.state.database), app.state.clock.now())


async def _forget_old_data_daily(app: FastAPI) -> None:
    while True:
        await asyncio.sleep(24 * 3600)
        try:
            await asyncio.to_thread(_forget_old_data, app)
        except Exception as error:
            # A database away for a moment must not stop the deletions of the next days.
            logger.error("The old data could not be deleted: %s.", type(error).__name__)


class _ClassChatSettings:
    """The chat model of a student: only the one chosen for classes."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def chat_provider(self) -> LlmProvider | None:
        provider: LlmProvider | None = self.app.state.platform_offer.class_chat_provider()
        return provider


class _PublicChatSettings:
    """The chat model of a visitor: only the one chosen for the public, never the model of the settings page."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def chat_provider(self) -> LlmProvider | None:
        provider: LlmProvider | None = self.app.state.platform_offer.public_chat_provider()
        return provider


class _AppChatModels:
    """The chat models of the moment: the tests replace app.state.chat_models."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> ChatModel:
        factory = self.app.state.chat_models
        created: ChatModel = factory.create(provider, retry_passing_failures)
        return created


class _ChosenEmbeddingModel:
    """The model chosen for vectorization, read from the settings of the application when asked (the tests replace them)."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def embedding_provider(self) -> LlmProvider | None:
        provider: LlmProvider | None = self.app.state.llm_settings.embedding_provider()
        return provider


class _EmbeddingModels:
    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> EmbeddingModel:
        model: EmbeddingModel = self.app.state.embedding_models.create(provider, retry_passing_failures)
        return model


def _openai_key(app: FastAPI) -> str | None:
    from livingpaper.web.pages.chat import openai_moderation_key_of

    return openai_moderation_key_of(app)


def _openrouter_key(app: FastAPI) -> str | None:
    try:
        return openrouter_key(app.state.llm_settings.repository.load())
    except SettingsFileError:
        return None


def _load_examples(catalog: JsonExampleCatalog) -> None:
    """The examples are read at start, like the prompts: one that is not valid is ignored with a warning, the others stay. Only
    the name of the file and the reason are logged, never its content."""
    listing = catalog.list()
    for ignored in listing.unreadable:
        logger.warning("The example %s is ignored: %s.", ignored.storage_name, ignored.reason)
    logger.info("%d examples are offered.", len(listing.books))

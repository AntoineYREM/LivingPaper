"""The analysis in the background, in the running application, with a fake model (the .NET AnalysisWorkerTests): a book sent is
analyzed, one at a time; a failed one is retried from the page and resumes; a restart finds again what it cut; deleting a book stops
its analysis."""

import asyncio
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.application.book_service import BookService
from livingpaper.application.chat_models import ChatFailureKind, ChatProviderError
from livingpaper.application.chat_models import ChatMessage as ChatMessageType
from livingpaper.application.passages import BookKey, BookShelf
from livingpaper.domain.book import Book, BookId, BookStatus
from tests.analysis_fakes import EMBEDDING, ChosenModel, FakeEmbeddings, KeyedPrompts, ModelCall, ScriptedModels, default_reply
from tests.chat_fakes import ChatModels
from tests.web.conftest import AppFactory

TOKEN_FIELD = "__RequestVerificationToken"
TEXT = "Page one text.\fPage two text."


class Running:
    def __init__(self, app: FastAPI, client: TestClient, model: ScriptedModels) -> None:
        self.app = app
        self.client = client
        self.model = model

    @property
    def books(self) -> BookService:
        service: BookService = self.app.state.book_service
        return service

    def send(self, title: str = "The Lighthouse") -> BookId:
        book = Book(BookId.from_title(title, lambda slug: False), title, "book.pdf", datetime.now(UTC))
        self.books.books.save(book)
        self.books.texts.save(book.id, TEXT)
        self.app.state.analysis_worker.enqueue(book.id)
        return book.id

    def book(self, book_id: BookId) -> Book | None:
        return self.books.books.get(book_id)

    def wait_for(self, book_id: BookId, *statuses: BookStatus) -> Book:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            book = self.book(book_id)
            if book is not None and book.status in statuses and not self.app.state.analysis_worker.is_queued(book_id):
                return book
            time.sleep(0.02)
        raise AssertionError(f"The book {book_id} did not reach {statuses}.")

    def token(self) -> str:
        page = self.client.get("/import").text
        start = page.index(f'name="{TOKEN_FIELD}" value="') + len(f'name="{TOKEN_FIELD}" value="')
        return page[start : page.index('"', start)]


@contextmanager
def running(make_app: AppFactory, chosen: bool = True, before: Callable[[FastAPI], None] | None = None) -> Iterator[Running]:
    """The application served, with a fake model chosen to analyze books (or none), and prompts that name their step."""
    app = make_app()
    model = ScriptedModels()
    app.state.chat_models = model
    app.state.prompts = KeyedPrompts()
    app.state.llm_settings = ChosenModel() if chosen else ChosenModel(None)
    if before is not None:
        before(app)
    with TestClient(app, follow_redirects=False) as client:
        yield Running(app, client, model)


def test_a_book_sent_is_analyzed_in_the_background_until_its_characters_are_there(make_app: AppFactory) -> None:
    with running(make_app) as site:
        book = site.wait_for(site.send(), BookStatus.DONE, BookStatus.FAILED)

    assert book.status == BookStatus.DONE
    assert [character.name for character in book.characters] == ["Argan", "Toinette"]
    assert site.books.texts.read(book.id) is None


def test_with_no_model_chosen_the_book_fails_and_says_so(make_app: AppFactory) -> None:
    with running(make_app, chosen=False) as site:
        book = site.wait_for(site.send(), BookStatus.FAILED)

    assert book.error_code == "NoModel"


def test_books_are_analyzed_one_at_a_time(make_app: AppFactory) -> None:
    active: set[str] = set()
    together: list[int] = []

    async def handler(call: ModelCall, number: int) -> str:
        title = call.system.split("bookTitle=")[1].split(" ")[0]
        active.add(title)
        together.append(len(active))
        await asyncio.sleep(0.01)
        active.discard(title)
        return default_reply(call, number)

    with running(make_app) as site:
        site.model.handler = handler
        sent = [site.send(f"Book{number}") for number in range(3)]
        done = [site.wait_for(book_id, BookStatus.DONE) for book_id in sent]

    assert len(done) == 3 and max(together) == 1


def test_a_failed_analysis_is_retried_from_the_library_and_resumes_without_paying_again(make_app: AppFactory) -> None:
    with running(make_app) as site:

        def merge_fails(call: ModelCall, number: int) -> str:
            if call.step == "analysis.mergeCharacters":
                raise ChatProviderError(ChatFailureKind.HTTP, "busy", 503)
            return default_reply(call, number)

        site.model.handler = merge_fails
        book_id = site.send()
        assert site.wait_for(book_id, BookStatus.FAILED).error_code == "ModelUnreachable"
        site.model.handler = default_reply

        answer = site.client.post("/?handler=Retry", data={TOKEN_FIELD: site.token(), "id": str(book_id)})

        assert (answer.status_code, answer.headers["location"]) == (302, "/")
        assert site.wait_for(book_id, BookStatus.DONE).status == BookStatus.DONE
    assert site.model.calls_of("analysis.readPart") == 1  # The one part is not read again.
    assert site.model.calls_of("analysis.mergeCharacters") == 2


def test_a_failed_analysis_is_retried_from_its_page(make_app: AppFactory) -> None:
    with running(make_app, chosen=False) as site:
        book_id = site.send()
        site.wait_for(book_id, BookStatus.FAILED)
        site.app.state.llm_settings.provider = ChosenModel().provider

        answer = site.client.post(f"/books/{book_id}?handler=Retry", data={TOKEN_FIELD: site.token()})

        assert (answer.status_code, answer.headers["location"]) == (302, f"/books/{book_id}")
        assert "The Lighthouse" in site.client.get(answer.headers["location"]).text
        assert site.wait_for(book_id, BookStatus.DONE).status == BookStatus.DONE


@pytest.mark.parametrize("address", ["/?handler=Retry", "/books/the-lighthouse?handler=Retry"])
def test_a_book_that_did_not_stop_is_not_retried(make_app: AppFactory, address: str) -> None:
    with running(make_app) as site:
        book_id = site.send()
        site.wait_for(book_id, BookStatus.DONE)

        answer = site.client.post(address, data={TOKEN_FIELD: site.token(), "id": str(book_id)})

    assert answer.status_code == 404


def test_after_a_restart_a_waiting_book_is_analyzed_and_a_running_one_is_interrupted(make_app: AppFactory) -> None:
    def left_over(app: FastAPI) -> None:
        service: BookService = app.state.book_service
        for title, status in (("Waiting", BookStatus.WAITING), ("Cut", BookStatus.RUNNING)):
            book = Book(BookId.from_title(title, lambda slug: False), title, "book.pdf", datetime.now(UTC))
            book.status = status
            service.books.save(book)
            service.texts.save(book.id, TEXT)

    with running(make_app, before=left_over) as site:
        waiting = site.wait_for(BookId.from_title("Waiting", lambda slug: False), BookStatus.DONE)
        cut = site.book(BookId.from_title("Cut", lambda slug: False))

    assert waiting.status == BookStatus.DONE
    assert cut is not None and (cut.status, cut.error_code) == (BookStatus.FAILED, "Interrupted")
    assert all("bookTitle=Cut" not in call.system for call in site.model.calls)


def test_when_the_recovery_fails_the_application_stays_up_and_still_analyzes(
    make_app: AppFactory, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(app: FastAPI) -> None:
        def fail() -> None:
            raise OSError("disk of the book")

        app.state.book_service.recover = fail

    with caplog.at_level(logging.ERROR), running(make_app, before=broken) as site:
        book = site.wait_for(site.send(), BookStatus.DONE)

    assert book.status == BookStatus.DONE
    assert any("OSError" in record.getMessage() for record in caplog.records)
    assert all("disk of the book" not in record.getMessage() for record in caplog.records)


def test_deleting_a_book_while_it_is_analyzed_stops_the_analysis_and_nothing_is_written_afterwards(
    make_app: AppFactory, tmp_path: Path
) -> None:
    with running(make_app) as site:
        site.model.delay = 30
        book_id = site.send()
        deadline = time.monotonic() + 10
        while not site.model.calls and time.monotonic() < deadline:
            time.sleep(0.02)

        assert site.books.delete(book_id)
        time.sleep(0.2)

        assert site.book(book_id) is None
        assert not site.app.state.analysis_worker.is_queued(book_id)
    assert not (tmp_path / "data" / "books" / f"{book_id}.json").exists()


def test_the_key_never_reaches_the_logs_of_the_analysis(make_app: AppFactory, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG), running(make_app) as site:

        def refused(call: ModelCall, number: int) -> str:
            raise ChatProviderError(ChatFailureKind.HTTP, "refused sk-secret-key-123", 401)

        site.model.handler = refused
        site.wait_for(site.send(), BookStatus.FAILED)

    assert all("sk-secret-key-123" not in record.getMessage() for record in caplog.records)
    assert any("ModelRefused" in record.getMessage() for record in caplog.records)


# ---- The passages, with the real data/rag.db and a fake model for vectorization ----


def with_vectors(embeddings: FakeEmbeddings) -> Callable[[FastAPI], None]:
    def prepare(app: FastAPI) -> None:
        app.state.llm_settings = ChosenModel(embedding=EMBEDDING)
        app.state.embedding_models = embeddings

    return prepare


def test_the_passages_of_a_book_are_kept_and_indexed_at_the_end_of_its_analysis(make_app: AppFactory) -> None:
    embeddings = FakeEmbeddings()
    with running(make_app, before=with_vectors(embeddings)) as site:
        book_id = site.send()
        book = site.wait_for(book_id, BookStatus.DONE, BookStatus.FAILED)

        assert book.status == BookStatus.DONE and book.embedding_tokens > 0
        state = site.app.state.passages.get_state(BookKey(BookShelf.LIBRARY, str(book_id)))
        assert state is not None and (state.passages, state.embedding_model) == (1, "bge-m3")
        page = site.client.get(f"/books/{book_id}").text
        assert "Passages of the book" in page and "Indexed: 1 passage, with bge-m3." in page
        assert "Export" in page


def test_a_failed_indexing_is_asked_again_from_the_page_and_runs_in_the_background(make_app: AppFactory) -> None:
    embeddings = FakeEmbeddings()
    embeddings.failure = ChatProviderError(ChatFailureKind.HTTP, "refused", 401)
    with running(make_app, before=with_vectors(embeddings)) as site:
        book_id = site.send()
        site.wait_for(book_id, BookStatus.DONE)
        page = site.client.get(f"/books/{book_id}").text
        assert "The key of the model for vectorization was refused." in page and "Retry indexing" in page

        embeddings.failure = None
        answer = site.client.post(f"/books/{book_id}?handler=Reindex", data={TOKEN_FIELD: site.token()})

        assert answer.status_code == 302 and answer.headers["location"] == f"/books/{book_id}"
        deadline = time.monotonic() + 10
        while site.app.state.analysis_worker.is_queued(book_id) and time.monotonic() < deadline:
            time.sleep(0.02)
        panel = site.client.get(f"/books/{book_id}?handler=Passages").text
        assert "Indexed: 1 passage, with bge-m3." in panel and 'data-state="stopped"' in panel
        book = site.book(book_id)
        assert book is not None and book.status == BookStatus.DONE and book.index_error_code is None
        # Nothing more to do: the page just shows what it is.
        again = site.client.post(f"/books/{book_id}?handler=Reindex", data={TOKEN_FIELD: site.token()})
        assert again.status_code == 302 and not site.app.state.analysis_worker.is_queued(book_id)


def test_without_a_model_for_vectorization_the_page_of_a_book_says_nothing_of_passages(make_app: AppFactory) -> None:
    with running(make_app) as site:
        book_id = site.send()
        site.wait_for(book_id, BookStatus.DONE)

        assert "Passages of the book" not in site.client.get(f"/books/{book_id}").text
        assert site.client.get(f"/books/{book_id}?handler=Passages").status_code == 404
        assert site.client.post("/books/missing?handler=Reindex", data={TOKEN_FIELD: site.token()}).status_code == 404


def test_the_library_says_which_books_hold_passages_in_their_export(make_app: AppFactory) -> None:
    with running(make_app, before=with_vectors(FakeEmbeddings())) as site:
        site.wait_for(site.send(), BookStatus.DONE)

        assert "This file holds the text of the book" in site.client.get("/").text


def test_the_chat_with_a_character_of_an_indexed_book_gets_its_passages(make_app: AppFactory) -> None:
    chat = ChatModels()

    def prepare(app: FastAPI) -> None:
        with_vectors(FakeEmbeddings())(app)

        class Choices:
            def analysis_enabled(self) -> bool:
                return True

            def chat_available(self) -> bool:
                return True

        app.state.model_choices = Choices()

    with running(make_app, before=prepare) as site:
        # The analyzer keeps the model it was made with; the chat takes the one of the moment.
        site.app.state.chat_models = ScriptedModelsWithChat(site.model, chat)
        book_id = site.send()
        site.wait_for(book_id, BookStatus.DONE)
        answer = site.client.post(
            f"/books/{book_id}/characters/1/chat?handler=Message",
            json={"messages": [{"role": "user", "content": "What happened on page two?"}]},
            headers={"RequestVerificationToken": site.token()},
        )

        assert answer.status_code == 200 and answer.text.splitlines()[-1] == '{"type": "done"}'
        assert "story=[chat.passages]" in chat.system() and "Page two text." in chat.system()


class ScriptedModelsWithChat:
    """The analysis model of the test for the analysis, the chat model for the chat."""

    def __init__(self, analysis: ScriptedModels, chat: ChatModels) -> None:
        self.analysis, self.chat = analysis, chat

    def create(self, provider: object, retry_passing_failures: bool = True) -> object:
        return self

    async def complete(self, messages: list[ChatMessageType], usage: object = None) -> str:
        return await self.analysis.complete(messages, usage)  # type: ignore[arg-type]

    def stream(self, messages: list[ChatMessageType], usage: object = None) -> object:
        return self.chat.stream(messages)


def wait_until_free(site: Running, book_id: BookId, shelf: BookShelf = BookShelf.LIBRARY) -> None:
    deadline = time.monotonic() + 10
    while site.app.state.analysis_worker.is_queued(book_id, shelf) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not site.app.state.analysis_worker.is_queued(book_id, shelf)


def test_an_example_is_indexed_from_its_page_in_the_background(make_app: AppFactory) -> None:
    with running(make_app, before=with_vectors(FakeEmbeddings())) as site:
        page = site.client.get("/books/cyrano-de-bergerac").text
        assert "Passages of the book" in page and "handler=Reindex" in page

        answer = site.client.post("/books/cyrano-de-bergerac?handler=Reindex", data={TOKEN_FIELD: site.token()})

        assert answer.status_code == 302
        cyrano = BookId.parse("cyrano-de-bergerac")
        wait_until_free(site, cyrano, BookShelf.EXAMPLES)
        state = site.app.state.passages.get_state(BookKey(BookShelf.EXAMPLES, "cyrano-de-bergerac"))
        assert state is not None and state.embedding_model == "bge-m3" and not state.unchecked
        assert "Indexed:" in site.client.get("/books/cyrano-de-bergerac?handler=Passages").text


def test_the_vectors_of_an_imported_book_are_checked_in_the_background(make_app: AppFactory) -> None:
    embeddings = FakeEmbeddings()
    with running(make_app, before=with_vectors(embeddings)) as site:
        book_id = site.send()
        site.wait_for(book_id, BookStatus.DONE)
        exported = site.client.get(f"/books/{book_id}/export").content
        site.client.post("/?handler=Delete", data={TOKEN_FIELD: site.token(), "id": str(book_id)})
        calls = len(embeddings.calls)

        answer = site.client.post(
            "/import", data={TOKEN_FIELD: site.token()}, files={"file": ("book.json", exported, "application/json")}
        )

        assert answer.status_code == 302 and answer.headers["location"] == f"/books/{book_id}"
        wait_until_free(site, book_id)
        state = site.app.state.passages.get_state(BookKey(BookShelf.LIBRARY, str(book_id)))
        assert state is not None and not state.unchecked
        # One passage sent to check them: nothing else is computed.
        assert len(embeddings.calls) == calls + 1

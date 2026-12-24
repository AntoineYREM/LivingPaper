"""PAPER-172: the button of the page of a book that has its pictures and first words chosen by the model."""

from fastapi.testclient import TestClient

from livingpaper.application.chat_models import ChatFailureKind, ChatMessage, ChatProviderError, UsageMeter
from livingpaper.domain.book import Book
from tests.analysis_fakes import first_words_reply, scenery_reply
from tests.chat_fakes import ChatModels
from tests.samples import complete_book
from tests.web.conftest import AppFactory
from tests.web.test_character_and_chat_pages import TOKEN_FIELD, Site


class Painter(ChatModels):
    """Answers each of the two prompts."""

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        self.completed.append(messages)
        return scenery_reply() if "[book.scenery]" in messages[0].content else first_words_reply()


def _choose(client: TestClient, site: Site, book: Book) -> tuple[int, str]:
    answer = client.post(f"/books/{book.id}?handler=Pictures", data={TOKEN_FIELD: site.token})
    return answer.status_code, answer.text


def test_the_pictures_of_a_book_are_chosen_once(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)
    site.models = Painter()
    site.app.state.chat_models = site.models
    before = site.client.get(f"/books/{book.id}").text

    first, _ = _choose(site.client, site, book)
    after = site.client.get(f"/books/{book.id}").text
    second, _ = _choose(site.client, site, book)

    assert "handler=Pictures" in before and "Hello from 1." not in before
    assert (first, second, len(site.models.completed)) == (302, 302, 2)
    assert "handler=Pictures" not in after and "Hello from 1." in after and "phare" in after


def test_a_choice_that_fails_changes_nothing_and_says_so(make_app: AppFactory) -> None:
    book = complete_book()
    site = Site(make_app, book)
    site.models.rewritten = ChatProviderError(ChatFailureKind.HTTP, "no", 500)
    failed, page = _choose(site.client, site, book)
    site.app.state.drawing.add(str(book.id))
    busy, busy_page = _choose(site.client, site, book)

    assert (failed, busy) == (200, 200)
    assert "Nothing was changed" in page and "already being chosen" in busy_page
    kept = site.app.state.library.books.get(book.id)
    assert kept is not None and kept.scenery is None


def test_an_example_has_no_button_and_its_pictures_cannot_be_changed(make_app: AppFactory) -> None:
    site = Site(make_app)
    page = site.client.get("/books/cyrano-de-bergerac").text
    answer = site.client.post("/books/cyrano-de-bergerac?handler=Pictures", data={TOKEN_FIELD: site.token})

    assert "handler=Pictures" not in page and answer.status_code == 404

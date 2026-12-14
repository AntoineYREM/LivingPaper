"""The steps of an analysis kept in data/analysis.db: a failed analysis resumes from them, even after a restart, and deleting the book
forgets them."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from livingpaper.application.book_analyzer import BookAnalyzer
from livingpaper.application.chat_models import ChatFailureKind, ChatProviderError
from livingpaper.domain.book import Book, BookId, BookStatus
from livingpaper.persistence.analysis_checkpoints import FILE_NAME, SqliteAnalysisSteps, open_checkpointer
from tests.analysis_fakes import ChosenModel, KeyedPrompts, MemoryBooks, MemoryTexts, ModelCall, ScriptedModels, default_reply


class Setup:
    def __init__(self, data: Path) -> None:
        self.data = data
        self.books = MemoryBooks()
        self.texts = MemoryTexts()
        self.model = ScriptedModels()
        self.book = Book(BookId.new(), "The Lighthouse", "book.pdf", datetime.now(UTC))
        self.books.save(self.book)
        self.texts.save(self.book.id, "Page one.")

    def analyze(self) -> object:
        """One run, with the checkpointer opened and closed around it: a restart between two runs."""

        async def run() -> object:
            async with open_checkpointer(self.data) as checkpointer:
                analyzer = BookAnalyzer(self.books, self.texts, ChosenModel(), self.model, KeyedPrompts(), checkpointer)
                return await analyzer.analyze(self.book.id)

        return asyncio.run(run())


def merge_fails(call: ModelCall, number: int) -> str:
    if call.step == "analysis.mergeCharacters":
        raise ChatProviderError(ChatFailureKind.HTTP, "busy", 503)
    return default_reply(call, number)


def has_steps(data: Path, book_id: BookId) -> bool:
    async def look() -> bool:
        async with open_checkpointer(data) as checkpointer:
            return await checkpointer.aget_tuple({"configurable": {"thread_id": str(book_id)}}) is not None

    return asyncio.run(look())


def test_a_failed_analysis_resumes_from_the_file_after_a_restart_and_leaves_nothing_once_done(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    setup.model.handler = merge_fails
    setup.analyze()
    assert (tmp_path / FILE_NAME).exists() and has_steps(tmp_path, setup.book.id)

    setup.model.handler = default_reply
    setup.book.status = BookStatus.WAITING
    setup.books.save(setup.book)
    assert setup.analyze() is None

    assert setup.model.calls_of("analysis.readPart") == 1
    assert not has_steps(tmp_path, setup.book.id)


def test_forgetting_a_book_deletes_its_steps_only(tmp_path: Path) -> None:
    first, second = Setup(tmp_path), Setup(tmp_path)
    for setup in (first, second):
        setup.model.handler = merge_fails
        setup.analyze()

    SqliteAnalysisSteps(tmp_path).forget(first.book.id)

    assert not has_steps(tmp_path, first.book.id)
    assert has_steps(tmp_path, second.book.id)


def test_forgetting_with_no_file_does_nothing(tmp_path: Path) -> None:
    SqliteAnalysisSteps(tmp_path).forget(BookId.new())

    assert not (tmp_path / FILE_NAME).exists()

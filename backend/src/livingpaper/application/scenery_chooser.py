"""Has a model choose the scenery of a book (domain/scenery.py): the landscape and the looks of its characters in one call, their
first words in another. At the end of an analysis, or on a click for a book that has none.

The pictures are a comfort: nothing here stops an analysis. Without a usable reply the book keeps the simple scenery that the
program chooses (default_scenery)."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Any

from livingpaper.application.book_service import BookService
from livingpaper.application.chat_models import ChatMessage, ChatModelFactory
from livingpaper.application.prompts import PromptKeys, PromptProvider, PromptVariables
from livingpaper.application.settings import SettingsFileError
from livingpaper.application.settings_service import SettingsService
from livingpaper.domain.book import Book, BookStatus, Character
from livingpaper.domain.scenery import Scenery, read_scenery

logger = logging.getLogger(__name__)

TRIES = 2

# Sends a system prompt and a user message, and gives the reply.
Complete = Callable[[str, str], Awaitable[str]]


class SceneryOutcome(StrEnum):
    DONE = "done"
    BUSY = "busy"
    NO_MODEL = "noModel"
    FAILED = "failed"


async def choose_scenery(
    complete: Complete, prompts: PromptProvider, title: str, summary: str, plot: str, characters: list[Character]
) -> Scenery | None:
    """None when no landscape could be read. Without the first words, the scenery is still good: the pages show the descriptions."""
    source = json.dumps(
        {
            "title": title,
            "summary": summary,
            "plot": plot,
            "characters": [
                {"position": item.position, "name": item.name, "description": item.short_description} for item in characters
            ],
        },
        ensure_ascii=False,
    )

    async def ask(key: str, expected: str) -> dict[str, Any] | None:
        try:
            system = prompts.render(key, {PromptVariables.BOOK_TITLE: title})
            for _ in range(TRIES):
                document = _read_object(await complete(system, source))
                if document is not None and isinstance(document.get(expected), dict | list):
                    return document
            logger.warning("The scenery of a book is not complete: the reply to %s could not be read.", key)
        except Exception as error:
            # Only the kind of error: its message could hold a passage of the book.
            logger.warning("The scenery of a book is not complete: %s stopped with %s.", key, type(error).__name__)
        return None

    pictures, words = await asyncio.gather(
        ask(PromptKeys.BOOK_SCENERY, "landscape"), ask(PromptKeys.BOOK_FIRST_WORDS, "characters")
    )
    if pictures is None:
        return None
    said = _by_position(words)
    drawn = _by_position(pictures)
    merged = [
        {
            "position": item.position,
            "palette": drawn.get(item.position, {}).get("palette"),
            "figure": drawn.get(item.position, {}).get("figure"),
            "words": said.get(item.position, {}).get("words"),
        }
        for item in characters
    ]
    return read_scenery({"landscape": pictures["landscape"], "characters": merged}, [item.position for item in characters])


def needs_scenery(book: Book) -> bool:
    """The book has no scenery, or one of its characters has no first words."""
    if book.scenery is None:
        return True
    looks = book.scenery.looks
    return any(item.position not in looks or not looks[item.position].words for item in book.characters)


class SceneryChooser:
    """The button "Choose the pictures" of the page of a book."""

    def __init__(
        self,
        books: BookService,
        settings: SettingsService,
        chat_models: ChatModelFactory,
        prompts: PromptProvider,
        under_way: set[str],
    ) -> None:
        self.books = books
        self.settings = settings
        self.chat_models = chat_models
        self.prompts = prompts
        # The books being drawn, shared by the requests of the application (one event loop): two clicks pay once.
        self.under_way = under_way

    async def choose(self, book: Book) -> SceneryOutcome:
        """book: one of the library, its analysis done."""
        key = str(book.id)
        if key in self.under_way:
            return SceneryOutcome.BUSY
        self.under_way.add(key)
        try:
            return await self._choose(book)
        finally:
            self.under_way.discard(key)

    async def _choose(self, book: Book) -> SceneryOutcome:
        if book.status != BookStatus.DONE or not needs_scenery(book):
            return SceneryOutcome.DONE
        try:
            provider = self.settings.analysis_provider()
        except SettingsFileError:
            provider = None
        if provider is None:
            return SceneryOutcome.NO_MODEL
        try:
            model = self.chat_models.create(provider)
        except ValueError:
            return SceneryOutcome.FAILED

        async def complete(system: str, user: str) -> str:
            return await model.complete([ChatMessage("system", system), ChatMessage("user", user)])

        scenery = await choose_scenery(
            complete, self.prompts, book.title, book.summary or "", book.plot_summary or "", book.characters
        )
        if scenery is None:
            return SceneryOutcome.FAILED
        saved = await asyncio.to_thread(self.books.save_scenery, book, scenery)
        return SceneryOutcome.DONE if saved else SceneryOutcome.FAILED


def _read_object(reply: str) -> dict[str, Any] | None:
    """A model often wraps its JSON in a code fence or a sentence: only what lies between the first "{" and the last "}" is read."""
    try:
        root = json.loads(reply[reply.index("{") : reply.rindex("}") + 1])
    except (ValueError, RecursionError):
        return None
    return root if isinstance(root, dict) else None


def _by_position(document: dict[str, Any] | None) -> dict[int, dict[str, Any]]:
    items = document.get("characters") if document is not None else None
    return {
        item["position"]: item
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and type(item.get("position")) is int
    }

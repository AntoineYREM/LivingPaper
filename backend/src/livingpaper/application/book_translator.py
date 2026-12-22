"""Translates, once, the texts of a book its pages show: the summary and the short descriptions of the characters. The analysis
writes them in English; the translation is kept with the book. One call to the model chosen for the analysis."""

import asyncio
import json
import logging
from enum import StrEnum
from typing import Any

from livingpaper.application.book_service import BookService
from livingpaper.application.chat_models import ChatMessage, ChatModelFactory, ChatProviderError
from livingpaper.application.prompts import PromptFileError, PromptKeys, PromptProvider, PromptVariables
from livingpaper.application.settings import SettingsFileError
from livingpaper.application.settings_service import SettingsService
from livingpaper.domain.book import Book, BookStatus, BookTexts
from livingpaper.domain.limits import CharacterLimits, clip

logger = logging.getLogger(__name__)


class TranslationOutcome(StrEnum):
    DONE = "done"
    BUSY = "busy"
    NO_MODEL = "noModel"
    FAILED = "failed"


class BookTranslator:
    def __init__(
        self,
        books: BookService,
        settings: SettingsService,
        chat_models: ChatModelFactory,
        prompts: PromptProvider,
        under_way: set[tuple[str, str]],
    ) -> None:
        self.books = books
        self.settings = settings
        self.chat_models = chat_models
        self.prompts = prompts
        # The translations being made, shared by the requests of the application (one event loop): two clicks pay once.
        self.under_way = under_way

    async def translate(self, book: Book, language: str, language_name: str) -> TranslationOutcome:
        """book: one of the library, its analysis done."""
        key = (str(book.id), language)
        if key in self.under_way:
            return TranslationOutcome.BUSY
        self.under_way.add(key)
        try:
            return await self._translate(book, language, language_name)
        finally:
            self.under_way.discard(key)

    async def _translate(self, book: Book, language: str, language_name: str) -> TranslationOutcome:
        if book.status != BookStatus.DONE or book.is_told_in(language):
            return TranslationOutcome.DONE
        try:
            provider = self.settings.analysis_provider()
        except SettingsFileError:
            provider = None
        if provider is None:
            return TranslationOutcome.NO_MODEL
        try:
            system = self.prompts.render(
                PromptKeys.BOOK_TRANSLATION,
                {PromptVariables.LANGUAGE: language_name, PromptVariables.BOOK_TITLE: book.title},
            )
            reply = await self.chat_models.create(provider).complete(
                [ChatMessage("system", system), ChatMessage("user", _source(book))]
            )
        except PromptFileError as error:
            logger.error("The translation prompt cannot be used: %s", error)
            return TranslationOutcome.FAILED
        except ChatProviderError as error:
            logger.warning("A book could not be translated: %s.", error.kind)
            return TranslationOutcome.FAILED
        texts = read_translation(reply, book)
        if texts is None:
            logger.warning("A book could not be translated: the reply is not the one asked for.")
            return TranslationOutcome.FAILED
        saved = await asyncio.to_thread(self.books.save_translation, book, language, texts)
        return TranslationOutcome.DONE if saved else TranslationOutcome.FAILED


def _source(book: Book) -> str:
    characters = [
        {"position": character.position, "name": character.name, "shortDescription": character.short_description}
        for character in book.characters
    ]
    return json.dumps({"summary": book.summary or "", "characters": characters}, ensure_ascii=False)


def read_translation(reply: str, book: Book) -> BookTexts | None:
    """None unless every text has its translation: half a page in another language would be worse than none. A model often wraps
    its JSON in a code fence or a sentence: only what lies between the first "{" and the last "}" is read."""
    try:
        root: Any = json.loads(reply[reply.index("{") : reply.rindex("}") + 1])
    except ValueError:
        return None
    if not isinstance(root, dict) or not isinstance(root.get("characters"), list):
        return None
    descriptions = {
        item["position"]: clip(item["shortDescription"].strip(), CharacterLimits.TRANSLATED_DESCRIPTION)
        for item in root["characters"]
        if isinstance(item, dict)
        and type(item.get("position")) is int
        and isinstance(item.get("shortDescription"), str)
        and item["shortDescription"].strip()
    }
    summary = root.get("summary")
    summary = clip(summary.strip(), CharacterLimits.TRANSLATED_SUMMARY) if isinstance(summary, str) else ""
    if descriptions.keys() != {character.position for character in book.characters} or (book.summary and not summary):
        return None
    return BookTexts(summary or None, descriptions)

"""Finds the passages of a book that answer the last message of a conversation (PassageRetriever in .NET; docs/specs/rag.md,
section 7). Whatever fails, the reply must still be written: a failure is told as a notice, never raised. Only a reader who leaves
stops it. The text of the queries and of the passages is never logged."""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from livingpaper.application.chat_models import ChatBill, ChatMessage, ChatModelFactory, EmbeddingModelFactory
from livingpaper.application.chat_options import ChatNotice, QueryMode, RagOptions
from livingpaper.application.passages import BookKey, FoundPassage, PassageIndex, PassageIndexUnusableError, same_embedding_model
from livingpaper.application.prompts import PromptKeys, PromptProvider, PromptVariables
from livingpaper.application.settings import SettingsFileError
from livingpaper.domain.book import Book, Character
from livingpaper.domain.limits import clip
from livingpaper.domain.providers import LlmProvider

logger = logging.getLogger(__name__)

# The longest query that is vectorized.
QUERY_LETTERS = 4000
# A rewritten query is one line: a model that writes pages is cut.
_REWRITTEN_LETTERS = 500
# The last message and the three before it; each is cut, so a long one does not hide the others.
_RECENT_MESSAGES = 4
_MESSAGE_LETTERS = 1000


@dataclass(frozen=True)
class Retrieval:
    """passages: those that answer the message, the closest first; None when the search failed, and the chat then uses the story."""

    passages: list[FoundPassage] | None
    notices: list[ChatNotice] = field(default_factory=list)


@dataclass(frozen=True)
class SearchableBook:
    """A book whose passages can be searched now: indexed, and checked, with the model chosen for vectorization."""

    key: BookKey
    provider: LlmProvider


class EmbeddingSettings(Protocol):
    """The part of the settings the search needs (SettingsService gives it). Raises SettingsFileError."""

    def embedding_provider(self) -> LlmProvider | None: ...


class PassageRetriever:
    def __init__(
        self,
        index: PassageIndex,
        settings: EmbeddingSettings,
        embeddings: EmbeddingModelFactory,
        models: ChatModelFactory,
        prompts: PromptProvider,
        options: RagOptions | None = None,
    ) -> None:
        self.index = index
        self.settings = settings
        self.embeddings = embeddings
        self.models = models
        self.prompts = prompts
        self.options = options or RagOptions()

    @property
    def count(self) -> int:
        return min(max(self.options.passages, 1), 10)

    async def searchable(self, key: BookKey) -> SearchableBook | Retrieval | None:
        """The book when its passages can be searched; None when the chat goes as without passages (no model for vectorization, or
        a book that is not indexed with it: its page then says so, and the chat says nothing); a failed Retrieval when the index
        cannot be read."""
        try:
            if self.index.check() is not None:
                return None
            chosen = self.settings.embedding_provider()
            if chosen is None:
                return None
            state = await asyncio.to_thread(self.index.get_state, key)
        except SettingsFileError:
            return None
        except PassageIndexUnusableError:
            return Retrieval(None, [ChatNotice.SEARCH_FAILED])
        if state is None or state.embedding_model is None or state.unchecked:
            return None
        if not same_embedding_model(state.embedding_model, chosen.model):
            return None
        return SearchableBook(key, chosen)

    async def find(
        self,
        book: Book,
        key: BookKey,
        character: Character,
        conversation: Sequence[ChatMessage],
        chat: LlmProvider,
        bill: ChatBill | None = None,
    ) -> Retrieval | None:
        """The passages for the last message, by the mode of the options (the tool mode searches as the recent one here)."""
        if not conversation:
            return None
        found = await self.searchable(key)
        if not isinstance(found, SearchableBook):
            return found
        notices: list[ChatNotice] = []
        mode = QueryMode.RECENT if self.options.mode == QueryMode.TOOL else self.options.mode
        query: str | None = None
        if mode == QueryMode.REWRITE:
            query = await self._rewrite(book, character, conversation, chat, bill)
            if query is None:
                notices.append(ChatNotice.REWRITE_FAILED)
                mode = QueryMode.RECENT
        queries = [clip(query or conversation[-1].content, QUERY_LETTERS)]
        # The recent messages say what "it" or "there" is, but they drown a new subject: both are searched, one passage for them
        # and the others for the last message. With a single message, or a single passage, the last message is enough.
        if query is None and mode == QueryMode.RECENT and len(conversation) > 1 and self.count > 1:
            recent = "\n".join(clip(message.content, _MESSAGE_LETTERS) for message in conversation[-_RECENT_MESSAGES:])
            queries.insert(0, clip(recent, QUERY_LETTERS))
        passages = await self.search(found, queries, bill)
        if passages:
            return Retrieval(passages, notices)
        return Retrieval(None, [*notices, ChatNotice.SEARCH_FAILED])

    async def search(self, book: SearchableBook, queries: list[str], bill: ChatBill | None = None) -> list[FoundPassage]:
        """The passages for one query (count of them), or for two (the closest of the first, then those of the second). Empty when
        the search failed or found nothing. One try, within the time limit: the reply can be written from the story."""
        try:
            async with asyncio.timeout(self.options.search_timeout):
                model = self.embeddings.create(book.provider, retry_passing_failures=False)
                if bill is not None:
                    bill.embedding_model_id = book.provider.id
                vectors = await model.embed(queries, None if bill is None else bill.embedding)
                first = await asyncio.to_thread(self.index.search, book.key, vectors[0], self.count if len(queries) == 1 else 1)
                if len(queries) == 1:
                    return first
                last = await asyncio.to_thread(self.index.search, book.key, vectors[1], self.count)
                return combine(first, last, self.count)
        except Exception as error:
            # The kind of error only: its message could hold a text.
            logger.warning("The passages of a book could not be searched: %s.", type(error).__name__)
            return []

    async def _rewrite(
        self,
        book: Book,
        character: Character,
        conversation: Sequence[ChatMessage],
        chat: LlmProvider,
        bill: ChatBill | None = None,
    ) -> str | None:
        """The query written by the chat model, on one line; None when it could not be written."""
        try:
            async with asyncio.timeout(self.options.rewrite_timeout):
                system = self.prompts.render(
                    PromptKeys.SEARCH_QUERY,
                    {PromptVariables.BOOK_TITLE: book.title, PromptVariables.CHARACTER_NAME: character.name},
                )
                transcript = "\n".join(
                    f"{'Reader' if message.role == 'user' else character.name}: {clip(message.content, _MESSAGE_LETTERS)}"
                    for message in conversation[-_RECENT_MESSAGES:]
                )
                reply = await self.models.create(chat, retry_passing_failures=False).complete(
                    [ChatMessage("system", system), ChatMessage("user", transcript)],
                    None if bill is None else bill.search,
                )
        except Exception as error:
            logger.warning("The search query could not be written: %s.", type(error).__name__)
            return None
        line = " ".join(reply.split()).strip('" «»“”')
        return clip(line, _REWRITTEN_LETTERS) if line else None


def combine(recent: Sequence[FoundPassage], last: Sequence[FoundPassage], count: int) -> list[FoundPassage]:
    """The closest passage of the search of the recent messages, then those of the search of the last message, a passage never
    twice, count in all."""
    result: list[FoundPassage] = []
    numbers: set[int] = set()
    for found in [*recent[:1], *last]:
        if found.passage.number not in numbers:
            numbers.add(found.passage.number)
            result.append(found)
    return result[:count]

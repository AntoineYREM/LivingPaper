"""A character of a book plays itself in a conversation (CharacterChatService in .NET). The model chosen for the chat plays the
character from its sheet; the prompts are those of data/prompts.json, read again at every message. Nothing is stored: the browser
sends the whole conversation with each message. The text of the messages is never logged.

Each message runs a small LangGraph graph:

    find -> answer                         (RAG_QUERY_MODE rewrite, recent or last: the passages are searched, then the reply)
    decide -> answer, or decide -> end     (RAG_QUERY_MODE tool: the model answers at once, or asks to search the passages)

For a book indexed with the model chosen for vectorization, the passages found take the place of the story in the prompt; for any
other book the character gets the whole story. The reply comes out piece by piece, with the notices of the search before it."""

import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal, Protocol, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from livingpaper.application.chat_models import (
    ChatBill,
    ChatFailureKind,
    ChatMessage,
    ChatProviderError,
    ConversationModel,
    ConversationModelFactory,
    SearchTool,
)
from livingpaper.application.chat_options import ChatNotice, QueryMode, RagOptions
from livingpaper.application.conversation import ConversationLimits
from livingpaper.application.passage_retriever import QUERY_LETTERS, Asked, PassageRetriever, Retrieval, SearchableBook
from livingpaper.application.passages import BookKey, BookShelf, FoundPassage, text_to_vectorize
from livingpaper.application.prompts import PromptFileError, PromptKeys, PromptProvider, PromptVariables
from livingpaper.application.settings import SettingsFileError
from livingpaper.application.tracing import NoTracing, Tracing
from livingpaper.domain.book import Book, Character
from livingpaper.domain.limits import clip
from livingpaper.domain.providers import LlmProvider

logger = logging.getLogger(__name__)

# The trace of one message: the calls of the graph to the models are its observations (docs/langfuse.md).
CHAT_TRACE = "character-chat"


def is_conversation_id(text: object) -> bool:
    """32 lowercase hexadecimal digits, not all zeros: what the page makes. Anything else is ignored, never trusted."""
    return (
        isinstance(text, str)
        and len(text) == 32
        and all(character in "0123456789abcdef" for character in text)
        and text != "0" * 32
    )


# The name the model sees for the tool of the tool mode.
SEARCH_TOOL_NAME = "search_passages"
# A provider or a model that does not take tools refuses the call with one of these.
_TOOLS_REFUSED = (400, 404, 405, 422, 501)


class ChatFailure(StrEnum):
    """Why a reply could not be written. The value is the code the page knows and turns into a sentence; never the message of the
    provider, which could repeat a key or an address."""

    # No language model is chosen for the chat (or its key can no longer be read).
    NO_MODEL = "noModel"
    # The model cannot be reached, or kept failing after the retries.
    MODEL_UNREACHABLE = "modelUnreachable"
    # The connection to the model was lost before the end of its reply.
    REPLY_CUT = "replyCut"
    # The provider refused for good: a wrong key, an unknown model (HTTP 400, 401, 403, 404).
    MODEL_REFUSED = "modelRefused"
    CONTENT_FILTERED = "contentFiltered"
    # The reply came in a form the application cannot read, or with no text.
    INVALID_REPLY = "invalidReply"
    # The reply was far longer, in size or in time, than a reply can be.
    REPLY_TOO_LONG = "replyTooLong"
    PROMPT_FILE = "promptFile"
    UNEXPECTED = "unexpected"


class ChatReplyError(Exception):
    """A reply could not be written: raised at its start or in its middle, with a code and nothing else."""

    def __init__(self, failure: ChatFailure) -> None:
        super().__init__(f"The reply could not be written: {failure}.")
        self.failure = failure


@dataclass(frozen=True)
class ChatEvent:
    """What the reader gets, in order: notices (a ChatNotice), then the pieces of the reply (text)."""

    kind: Literal["notice", "text"]
    value: str


class ChatSettings(Protocol):
    """The models chosen in the settings. Raises SettingsFileError."""

    def chat_provider(self) -> LlmProvider | None: ...


class _State(TypedDict, total=False):
    book: Book
    character: Character
    key: BookKey
    conversation: list[ChatMessage]
    provider: LlmProvider
    # The passages that take the place of the story; None for the story.
    passages: list[FoundPassage] | None
    # The model answered while it was given the tool: the reply is written.
    answered: bool
    bill: ChatBill | None
    # What the page showed as the first words of the character.
    opening: Sequence[str]


class CharacterChat:
    def __init__(
        self,
        settings: ChatSettings,
        models: ConversationModelFactory,
        prompts: PromptProvider,
        retriever: PassageRetriever | None = None,
        options: RagOptions | None = None,
        tracing: Tracing | None = None,
    ) -> None:
        self.settings = settings
        self.tracing = tracing or NoTracing()
        self.models = models
        self.prompts = prompts
        self.retriever = retriever
        self.options = options or RagOptions()
        self._graph = self._build()

    async def reply(
        self,
        book: Book,
        character: Character,
        conversation: Sequence[ChatMessage],
        shelf: BookShelf = BookShelf.LIBRARY,
        conversation_id: str | None = None,
        bill: ChatBill | None = None,
        opening: Sequence[str] = (),
    ) -> AsyncIterator[ChatEvent]:
        """The notices, then the reply piece by piece as the model writes it. The conversation must have been checked
        (check_conversation): only its last MAX_SENT_MESSAGES messages go to the model. conversation_id: the id the page made for
        the conversation it shows (32 hexadecimal digits, see is_conversation_id): each message is a
        trace, and the traces of a conversation share it as their session. opening: the first words of the character shown by the
        page before the user wrote: the character knows it said them.
        Raises ChatReplyError."""
        state: _State = {
            "book": book,
            "character": character,
            "key": BookKey(shelf, str(book.id)),
            "conversation": list(conversation)[-ConversationLimits.MAX_SENT_MESSAGES :],
            "provider": self._chosen_provider(),
            "passages": None,
            "answered": False,
            "bill": bill,
            "opening": opening,
        }
        if bill is not None:
            bill.chat_model_id = state["provider"].id
        try:
            config = self.tracing.config(
                CHAT_TRACE,
                metadata={"book.id": str(book.id), "character.position": str(character.position)},
                session_id=conversation_id if is_conversation_id(conversation_id) else None,
            )
            async for event in self._graph.astream(state, config, stream_mode="custom"):
                yield event
        except ChatReplyError:
            raise
        except ChatProviderError as error:
            raise ChatReplyError(_classify(error)) from None
        except PromptFileError:
            raise ChatReplyError(ChatFailure.PROMPT_FILE) from None

    # ---- The graph ----

    def _build(self) -> Any:
        builder: StateGraph[_State] = StateGraph(_State)
        builder.add_node("find", self._find)
        builder.add_node("decide", self._decide)
        builder.add_node("answer", self._answer)
        tool = self.options.mode == QueryMode.TOOL and self.retriever is not None
        builder.add_edge(START, "decide" if tool else "find")
        builder.add_edge("find", "answer")
        builder.add_conditional_edges("decide", lambda state: END if state.get("answered") else "answer", ["answer", END])
        builder.add_edge("answer", END)
        return builder.compile()

    async def _find(self, state: _State) -> dict[str, Any]:
        """The passages for the message, searched before the reply."""
        if self.retriever is None:
            return {}
        retrieval = await self.retriever.find(
            state["book"],
            state["key"],
            state["character"],
            state["conversation"],
            state["provider"],
            bill=state.get("bill"),
        )
        return self._found(retrieval)

    async def _decide(self, state: _State) -> dict[str, Any]:
        """The model gets the tool: it answers at once, or says what to search, and the passages found are given to the reply. A
        model or a provider that does not take tools gets the passages of the recent mode."""
        retriever = self.retriever
        if retriever is None:
            return {}
        searchable = await retriever.searchable(state["key"])
        if not isinstance(searchable, SearchableBook):
            return self._found(searchable)
        system = self._system_prompt(state, self._tool_story(state))
        tool = SearchTool(
            SEARCH_TOOL_NAME,
            self.prompts.render(
                PromptKeys.SEARCH_TOOL,
                {PromptVariables.BOOK_TITLE: state["book"].title, PromptVariables.CHARACTER_NAME: state["character"].name},
            ),
        )
        model = self._model(state["provider"])
        bill = state.get("bill")
        try:
            decision = await model.answer_or_search(
                [ChatMessage("system", system), *state["conversation"]],
                tool,
                None if bill is None else bill.reply,
            )
        except ChatProviderError as error:
            if error.kind != ChatFailureKind.HTTP or error.status_code not in _TOOLS_REFUSED:
                raise
            logger.warning(
                "The chat model does not take tools (HTTP %s): the passages are searched before the reply.", error.status_code
            )
            return await self._find(state)
        if decision.text is not None:
            get_stream_writer()(ChatEvent("text", decision.text))
            return {"answered": True}
        asked = Asked(state["book"].title, state["character"].name, state["conversation"])
        passages = await retriever.search(searchable, [clip(decision.query or "", QUERY_LETTERS)], state.get("bill"), asked)
        return self._found(Retrieval(passages, []) if passages else Retrieval(None, [ChatNotice.SEARCH_FAILED]))

    async def _answer(self, state: _State) -> dict[str, Any]:
        passages = state.get("passages")
        story = self._passages_story(state, passages) if passages is not None else self._story(state)
        messages = [ChatMessage("system", self._system_prompt(state, story)), *state["conversation"]]
        write = get_stream_writer()
        bill = state.get("bill")
        async for piece in self._model(state["provider"]).stream(messages, None if bill is None else bill.reply):
            write(ChatEvent("text", piece))
        return {}

    @staticmethod
    def _found(retrieval: Retrieval | None) -> dict[str, Any]:
        if retrieval is None:
            return {}
        write = get_stream_writer()
        for notice in retrieval.notices:
            logger.warning("The passages of a book could not be used as intended: %s.", notice)
            write(ChatEvent("notice", str(notice)))
        return {"passages": retrieval.passages}

    # ---- The prompts ----

    def _system_prompt(self, state: _State, story: str) -> str:
        book, character = state["book"], state["character"]
        if state["opening"]:
            said = {PromptVariables.CHARACTER_NAME: character.name, PromptVariables.OPENING: "\n".join(state["opening"])}
            story = f"{story}\n\n{self.prompts.render(PromptKeys.CHAT_OPENING, said)}".strip()
        return self.prompts.render(
            PromptKeys.CHAT_SYSTEM,
            {
                PromptVariables.BOOK_TITLE: book.title,
                PromptVariables.CHARACTER_NAME: character.name,
                PromptVariables.PROFILE: character.chat_profile,
                PromptVariables.STORY: story,
            },
        )

    def _story(self, state: _State) -> str:
        """The story section only exists for a book that has a story: an older book chats as before, with no empty section."""
        book = state["book"]
        if not (book.story_summary or "").strip():
            return ""
        return self.prompts.render(
            PromptKeys.CHAT_STORY,
            {
                PromptVariables.BOOK_TITLE: book.title,
                PromptVariables.CHARACTER_NAME: state["character"].name,
                PromptVariables.STORY_SUMMARY: book.story_summary or "",
            },
        )

    def _passages_story(self, state: _State, passages: list[FoundPassage]) -> str:
        book = state["book"]
        # In the order of the book, each under the scene it belongs to and who is there, as it was vectorized.
        ordered = sorted(passages, key=lambda found: found.passage.number)
        return self.prompts.render(
            PromptKeys.CHAT_PASSAGES,
            {
                PromptVariables.BOOK_TITLE: book.title,
                PromptVariables.CHARACTER_NAME: state["character"].name,
                PromptVariables.PLOT_SUMMARY: book.plot_summary or "",
                PromptVariables.PASSAGES: "\n\n".join(text_to_vectorize(found.passage) for found in ordered),
            },
        )

    def _tool_story(self, state: _State) -> str:
        book = state["book"]
        return self.prompts.render(
            PromptKeys.TOOL_STORY,
            {
                PromptVariables.BOOK_TITLE: book.title,
                PromptVariables.CHARACTER_NAME: state["character"].name,
                PromptVariables.PLOT_SUMMARY: book.plot_summary or "",
            },
        )

    # ---- The model ----

    def _chosen_provider(self) -> LlmProvider:
        try:
            provider = self.settings.chat_provider()
        except SettingsFileError:
            provider = None
        if provider is None:
            raise ChatReplyError(ChatFailure.NO_MODEL)
        return provider

    def _model(self, provider: LlmProvider) -> ConversationModel:
        try:
            return self.models.create(provider)
        except ValueError:
            raise ChatReplyError(ChatFailure.MODEL_UNREACHABLE) from None


def _classify(error: ChatProviderError) -> ChatFailure:
    if error.kind == ChatFailureKind.HTTP and error.status_code in (400, 401, 403, 404):
        return ChatFailure.MODEL_REFUSED
    return {
        ChatFailureKind.INVALID_RESPONSE: ChatFailure.INVALID_REPLY,
        ChatFailureKind.EMPTY_REPLY: ChatFailure.INVALID_REPLY,
        ChatFailureKind.REPLY_TOO_LONG: ChatFailure.REPLY_TOO_LONG,
        ChatFailureKind.STREAM_CUT: ChatFailure.REPLY_CUT,
        ChatFailureKind.CONTENT_FILTERED: ChatFailure.CONTENT_FILTERED,
    }.get(error.kind, ChatFailure.MODEL_UNREACHABLE)

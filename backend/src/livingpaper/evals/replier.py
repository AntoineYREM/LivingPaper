"""The character answers through the real chat of the application (ChatServiceReplier and ChatOverrideSettings in .NET): same
prompts, same profile, same story or passages of the book, same rules. Each question is a conversation of its own, so questions do
not influence each other."""

import time
from collections.abc import Mapping

from langchain_core.runnables import RunnableConfig

from livingpaper.application.character_chat import CharacterChat
from livingpaper.application.chat_models import ChatMessage
from livingpaper.application.tracing import Tracing
from livingpaper.domain.book import Book, Character
from livingpaper.domain.providers import LlmProvider
from livingpaper.evals.questions import EvalQuestion
from livingpaper.evals.recorder import RetrievalRecorder
from livingpaper.evals.runner import CharacterAnswer

# Every call of a try is in the trace of the try (docs/evals.md).
EVAL_TRACE = "character-eval"


class ChosenModels:
    """The models of the run, in place of what the site chose: the chat (and the search) of the application reads its models from
    here, so it plays with any model of the list without changing the site's own choice."""

    def __init__(self, chat: LlmProvider, embedding: LlmProvider | None = None) -> None:
        self.chat = chat
        self.embedding = embedding

    def chat_provider(self) -> LlmProvider | None:
        return self.chat

    def embedding_provider(self) -> LlmProvider | None:
        return self.embedding


class EvalTracing:
    """The tracing of the site, with every call put in the trace of the try: the chat names its trace "character-chat", the tool
    "character-eval", and nothing of a conversation id."""

    def __init__(self, inner: Tracing) -> None:
        self.inner = inner

    def config(
        self,
        trace_name: str,
        *,
        metadata: Mapping[str, str] | None = None,
        session_id: str | None = None,
        trace_id: str | None = None,
    ) -> RunnableConfig:
        config = self.inner.config(EVAL_TRACE, metadata=metadata)
        if config:
            config["run_name"] = trace_name
        return config


class ChatReplier:
    def __init__(self, chat: CharacterChat, book: Book, character: Character, recorder: RetrievalRecorder | None = None) -> None:
        self.chat = chat
        self.book = book
        self.character = character
        self.recorder = recorder

    async def reply(self, question: EvalQuestion) -> CharacterAnswer:
        conversation = [
            ChatMessage("assistant" if turn.from_character else "user", turn.content) for turn in question.conversation or ()
        ]
        conversation.append(ChatMessage("user", question.input))
        notices: list[str] = []
        pieces: list[str] = []
        if self.recorder is not None:
            self.recorder.begin()
        started = time.perf_counter()
        async for event in self.chat.reply(self.book, self.character, conversation):
            if event.kind == "notice":
                notices.append(event.value)
            else:
                pieces.append(event.value)
        seconds = time.perf_counter() - started
        trace = self.recorder.trace(question, notices, seconds) if self.recorder is not None else None
        return CharacterAnswer("".join(pieces), trace)

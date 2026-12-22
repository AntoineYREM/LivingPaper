"""A chat model that plays the provider in a conversation: it streams a reply, may be given the tool, and writes search queries."""

from collections.abc import AsyncIterator

from livingpaper.application.chat_models import ChatMessage, SearchTool, ToolReply, UsageMeter
from livingpaper.domain.providers import LlmProvider


class ChatModels:
    """reply: the pieces of the reply. cut_after: raised after that many pieces (0: before the first). decision: what the model
    does with the tool, or the error it raises. rewritten: the query it writes, or the error."""

    def __init__(self, *pieces: str) -> None:
        self.pieces = list(pieces) or ["Hello", ", reader."]
        self.failure: Exception | None = None
        self.cut_after = 0
        self.decision: ToolReply | Exception = ToolReply(text="At once.")
        self.rewritten: str | Exception = "Emma at the ball"
        self.summary: str | Exception = "Talked about the story."
        self.streamed: list[list[ChatMessage]] = []
        self.decided: list[tuple[list[ChatMessage], SearchTool]] = []
        self.completed: list[list[ChatMessage]] = []

    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> "ChatModels":
        return self

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        self.completed.append(messages)
        if usage is not None:
            usage.add(8, 0, 3)
        asked = " ".join(message.content for message in messages)
        if "Summarize this conversation" in asked:
            if isinstance(self.summary, Exception):
                raise self.summary
            return self.summary
        if isinstance(self.rewritten, Exception):
            raise self.rewritten
        return self.rewritten

    async def stream(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> AsyncIterator[str]:
        self.streamed.append(messages)
        if usage is not None:
            usage.add(10, 0, 4)
        for index, piece in enumerate(self.pieces):
            if self.failure is not None and index == self.cut_after:
                raise self.failure
            yield piece
        if self.failure is not None and self.cut_after >= len(self.pieces):
            raise self.failure

    async def answer_or_search(self, messages: list[ChatMessage], tool: SearchTool, usage: UsageMeter | None = None) -> ToolReply:
        self.decided.append((messages, tool))
        if usage is not None:
            usage.add(6, 0, 2)
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision

    def system(self) -> str:
        """The system prompt of the last reply streamed."""
        return self.streamed[-1][0].content

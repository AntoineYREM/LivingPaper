"""The chat with a character, with fake models (CharacterChatServiceTests and PassageRetrieverTests in .NET): the reply comes piece by
piece; an indexed book gives the passages that answer the message in place of the story; failures of the search are notices; the
tool mode lets the model decide when to search."""

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from langchain_core.runnables import RunnableConfig

from livingpaper.application.character_chat import CharacterChat, ChatEvent, ChatFailure, ChatReplyError
from livingpaper.application.chat_models import ChatBill, ChatFailureKind, ChatMessage, ChatProviderError, ToolReply
from livingpaper.application.chat_options import QueryMode, RagOptions
from livingpaper.application.conversation import ConversationLimits
from livingpaper.application.passage_retriever import PassageRetriever, combine
from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    FoundPassage,
    PassageIndexProblem,
    PassageScene,
    StoredPassage,
    text_to_vectorize,
)
from livingpaper.application.prompts import PromptFileError
from livingpaper.application.reranking import RerankError
from livingpaper.domain.book import Book, BookId, BookStatus, Character
from tests.analysis_fakes import EMBEDDING, ChosenModel, FakeEmbeddings, KeyedPrompts, MemoryPassageIndex, vector_of
from tests.chat_fakes import ChatModels, FakeReranker

EMMA = Character(1, "Emma", "The wife of Charles.", "I am Emma. I dream of Paris.")
PASSAGES = [
    StoredPassage(1, "Emma married Charles.", (PassageScene("The wedding.", ("Emma", "Charles")),)),
    StoredPassage(2, "The ball at La Vaubyessard.", ()),
    StoredPassage(3, "Rodolphe wrote a letter.", ()),
]


def hello(*earlier: str) -> list[ChatMessage]:
    messages = [ChatMessage("user" if index % 2 == 0 else "assistant", text) for index, text in enumerate(earlier)]
    return [*messages, ChatMessage("user", "Tell me about the ball.")]


class Bench:
    def __init__(self, mode: QueryMode = QueryMode.RECENT, indexed: bool = True) -> None:
        self.book = Book(BookId.new(), "Madame Bovary", "bovary.epub", datetime(2026, 12, 1, tzinfo=UTC))
        self.book.status = BookStatus.DONE
        self.book.story_summary = "Scene 1. Emma marries Charles."
        self.book.plot_summary = "Emma dreams and falls."
        self.book.characters = [EMMA]
        self.settings = ChosenModel(embedding=EMBEDDING)
        self.models = ChatModels()
        self.embeddings = FakeEmbeddings()
        self.index = MemoryPassageIndex()
        self.prompts = KeyedPrompts()
        self.options = RagOptions(mode=mode, passages=2)
        self.reranker: FakeReranker | None = None
        self.key = BookKey(BookShelf.LIBRARY, str(self.book.id))
        if indexed:
            self.index.save_passages(self.key, PASSAGES)
            self.index.save_vectors(self.key, "bge-m3", [vector_of(text_to_vectorize(passage)) for passage in PASSAGES])

    def chat(self) -> CharacterChat:
        retriever = PassageRetriever(
            self.index, self.settings, self.embeddings, self.models, self.prompts, self.options, self.reranker
        )
        return CharacterChat(self.settings, self.models, self.prompts, retriever, self.options)

    def run(self, conversation: list[ChatMessage] | None = None) -> tuple[list[ChatEvent], ChatFailure | None]:
        events: list[ChatEvent] = []

        async def read() -> None:
            async for event in self.chat().reply(self.book, EMMA, conversation or hello()):
                events.append(event)

        try:
            asyncio.run(read())
        except ChatReplyError as error:
            return events, error.failure
        return events, None


def text(*pieces: str) -> list[ChatEvent]:
    return [ChatEvent("text", piece) for piece in pieces]


def test_without_passages_the_character_gets_its_profile_and_the_story_and_answers_piece_by_piece() -> None:
    bench = Bench(indexed=False)

    assert bench.run() == (text("Hello", ", reader."), None)

    system = bench.models.system()
    assert system.startswith("[chat.system]") and "profile=I am Emma. I dream of Paris." in system
    assert "story=[chat.story]" in system and "storySummary=Scene 1. Emma marries Charles." in system
    assert bench.embeddings.calls == []


def test_a_book_without_a_story_chats_with_no_story_section() -> None:
    bench = Bench(indexed=False)
    bench.book.story_summary = None

    bench.run()

    assert "[chat.story]" not in bench.models.system()


def test_only_the_last_twenty_messages_go_to_the_model() -> None:
    bench = Bench(indexed=False)
    conversation = hello(*[f"message {number}" for number in range(30)])

    bench.run(conversation)

    sent = bench.models.streamed[0]
    assert len(sent) == ConversationLimits.MAX_SENT_MESSAGES + 1 and sent[1:] == conversation[-20:]


def test_an_indexed_book_gives_the_passages_found_in_the_order_of_the_book_in_place_of_the_story() -> None:
    bench = Bench()

    events, failure = bench.run(hello("Who are you?", "I am Emma."))

    assert failure is None and events == text("Hello", ", reader.")
    # Two searches: the recent messages, then the last one.
    assert bench.embeddings.calls == [["Who are you?\nI am Emma.\nTell me about the ball.", "Tell me about the ball."]]
    system = bench.models.system()
    assert "story=[chat.passages]" in system and "plotSummary=Emma dreams and falls." in system
    assert "[chat.story]" not in system
    first, second = system.index("Emma married Charles."), system.index("The ball at La Vaubyessard.")
    assert 0 < first < second and "[Scene: The wedding. | Present: Emma, Charles]" in system


def test_a_first_message_is_searched_alone() -> None:
    bench = Bench()

    bench.run()

    assert bench.embeddings.calls == [["Tell me about the ball."]]


@pytest.mark.parametrize("how", ["embedding", "index"])
def test_a_search_that_fails_is_a_notice_and_the_story_is_used(how: str) -> None:
    bench = Bench()
    if how == "embedding":
        bench.embeddings.failure = ChatProviderError(ChatFailureKind.UNREACHABLE, "down")
    chat = bench.chat()
    if how == "index":
        bench.index.problem = PassageIndexProblem.FILE_UNUSABLE
        bench.index.check = lambda: None  # type: ignore[method-assign]

    events: list[ChatEvent] = []

    async def read() -> None:
        async for event in chat.reply(bench.book, EMMA, hello()):
            events.append(event)

    asyncio.run(read())

    assert events == [ChatEvent("notice", "searchFailed"), *text("Hello", ", reader.")]
    assert "story=[chat.story]" in bench.models.system()


@pytest.mark.parametrize("state", ["no model", "unchecked", "other model", "unusable index"])
def test_a_book_that_cannot_be_searched_chats_with_its_story_and_no_notice(state: str) -> None:
    bench = Bench()
    if state == "no model":
        bench.settings.embedding = None
    elif state == "unchecked":
        bench.index.models[bench.key] = ("bge-m3", True)
    elif state == "other model":
        bench.index.models[bench.key] = ("nomic-embed-text", False)
    else:
        bench.index.problem = PassageIndexProblem.EXTENSION_MISSING

    assert bench.run() == (text("Hello", ", reader."), None)
    assert "story=[chat.story]" in bench.models.system() and bench.embeddings.calls == []


def test_the_rewrite_mode_searches_with_the_query_the_model_writes() -> None:
    bench = Bench(QueryMode.REWRITE)
    bench.models.rewritten = '  "Emma at\nthe ball"  '

    bench.run(hello("Hi", "Hello."))

    assert bench.embeddings.calls == [["Emma at the ball"]]
    transcript = bench.models.completed[0][1].content
    assert transcript == "Reader: Hi\nEmma: Hello.\nReader: Tell me about the ball."


def test_a_bill_counts_the_search_query_the_embeddings_and_the_reply() -> None:
    bench = Bench(QueryMode.REWRITE)
    bill = ChatBill()

    async def read() -> None:
        async for _ in bench.chat().reply(bench.book, EMMA, hello("Hi", "Hello."), bill=bill):
            pass

    asyncio.run(read())

    assert (bill.search.input_tokens, bill.search.output_tokens) == (8, 3)
    assert bill.embedding.input_tokens == 10
    assert (bill.reply.input_tokens, bill.reply.output_tokens) == (10, 4)
    assert bill.chat_model_id == "p1"
    assert bill.embedding_model_id == "p2"


def test_a_rewrite_that_fails_searches_the_recent_messages_with_a_notice() -> None:
    bench = Bench(QueryMode.REWRITE)
    bench.models.rewritten = ChatProviderError(ChatFailureKind.TIMED_OUT, "slow")

    events, _ = bench.run(hello("Hi", "Hello."))

    assert events[0] == ChatEvent("notice", "rewriteFailed")
    assert bench.embeddings.calls == [["Hi\nHello.\nTell me about the ball.", "Tell me about the ball."]]


def test_the_last_mode_searches_the_last_message_alone() -> None:
    bench = Bench(QueryMode.LAST)

    bench.run(hello("Hi", "Hello."))

    assert bench.embeddings.calls == [["Tell me about the ball."]]


def test_the_closest_of_the_recent_messages_comes_first_and_a_passage_is_never_given_twice() -> None:
    one, two, three = (FoundPassage(passage, 0.1) for passage in PASSAGES)

    assert combine([two, one], [two, three, one], 3) == [two, three, one]
    assert combine([], [one, two], 1) == [one]


# ---- The tool mode ----


def test_with_the_tool_the_model_may_answer_at_once_without_a_search() -> None:
    bench = Bench(QueryMode.TOOL)

    assert bench.run() == (text("At once."), None)

    messages, tool = bench.models.decided[0]
    assert tool.name == "search_passages" and tool.description.startswith("[chat.searchTool]")
    assert "story=[chat.toolStory]" in messages[0].content and "Emma married" not in messages[0].content
    assert bench.models.streamed == [] and bench.embeddings.calls == []


def test_with_the_tool_the_model_may_search_and_then_answers_with_the_passages() -> None:
    bench = Bench(QueryMode.TOOL)
    bench.models.decision = ToolReply(query="the ball at La Vaubyessard")

    assert bench.run(hello("Hi", "Hello.")) == (text("Hello", ", reader."), None)

    assert bench.embeddings.calls == [["the ball at La Vaubyessard"]]
    assert "story=[chat.passages]" in bench.models.system()


def test_a_model_that_does_not_take_tools_gets_the_passages_of_the_recent_mode() -> None:
    bench = Bench(QueryMode.TOOL)
    bench.models.decision = ChatProviderError(ChatFailureKind.HTTP, "tools?", 400)

    assert bench.run(hello("Hi", "Hello.")) == (text("Hello", ", reader."), None)

    assert len(bench.embeddings.calls[0]) == 2 and "story=[chat.passages]" in bench.models.system()


def test_with_the_tool_a_search_that_fails_is_a_notice_and_the_story_is_used() -> None:
    bench = Bench(QueryMode.TOOL)
    bench.models.decision = ToolReply(query="the ball")
    bench.embeddings.failure = ChatProviderError(ChatFailureKind.HTTP, "no", 500)

    events, _ = bench.run()

    assert events[0] == ChatEvent("notice", "searchFailed") and "story=[chat.story]" in bench.models.system()


def test_with_the_tool_a_book_that_is_not_indexed_chats_as_before() -> None:
    bench = Bench(QueryMode.TOOL, indexed=False)

    assert bench.run() == (text("Hello", ", reader."), None)
    assert bench.models.decided == []


# ---- What goes wrong ----


@pytest.mark.parametrize(
    ("error", "after", "failure"),
    [
        (ChatProviderError(ChatFailureKind.STREAM_CUT, "cut"), 1, ChatFailure.REPLY_CUT),
        (ChatProviderError(ChatFailureKind.HTTP, "no", 401), 0, ChatFailure.MODEL_REFUSED),
        (ChatProviderError(ChatFailureKind.HTTP, "busy", 503), 0, ChatFailure.MODEL_UNREACHABLE),
        (ChatProviderError(ChatFailureKind.CONTENT_FILTERED, "no"), 1, ChatFailure.CONTENT_FILTERED),
        (ChatProviderError(ChatFailureKind.EMPTY_REPLY, "?"), 2, ChatFailure.INVALID_REPLY),
        (ChatProviderError(ChatFailureKind.REPLY_TOO_LONG, "!"), 1, ChatFailure.REPLY_TOO_LONG),
    ],
)
def test_a_reply_that_fails_says_why_after_what_was_written(error: Exception, after: int, failure: ChatFailure) -> None:
    bench = Bench(indexed=False)
    bench.models.failure, bench.models.cut_after = error, after

    assert bench.run() == (text("Hello", ", reader.")[:after], failure)


def test_with_no_model_chosen_there_is_no_reply() -> None:
    bench = Bench()
    bench.settings.provider = None

    assert bench.run() == ([], ChatFailure.NO_MODEL)


def test_a_prompts_file_that_cannot_be_used_is_said() -> None:
    bench = Bench(indexed=False)
    bench.prompts.failure = PromptFileError("prompts.json", "chat.system", "the prompt is empty")

    assert bench.run() == ([], ChatFailure.PROMPT_FILE)


def test_a_wrong_address_of_the_model_is_unreachable() -> None:
    bench = Bench(indexed=False)

    def refuse(provider: object, retry_passing_failures: bool = True) -> ChatModels:
        raise ValueError("bad address")

    bench.models.create = refuse  # type: ignore[method-assign]

    assert bench.run() == ([], ChatFailure.MODEL_UNREACHABLE)


def test_the_book_of_an_example_is_searched_on_its_own_shelf() -> None:
    bench = Bench(indexed=False)
    key = BookKey(BookShelf.EXAMPLES, str(bench.book.id))
    bench.index.save_passages(key, PASSAGES)
    bench.index.save_vectors(key, "bge-m3", [vector_of(text_to_vectorize(passage)) for passage in PASSAGES])
    events: list[ChatEvent] = []

    async def read() -> None:
        async for event in bench.chat().reply(bench.book, EMMA, hello(), BookShelf.EXAMPLES):
            events.append(event)

    asyncio.run(read())

    assert "story=[chat.passages]" in bench.models.system()


class RecordingTracing:
    def __init__(self) -> None:
        self.traces: list[tuple[str, dict[str, str] | None, str | None]] = []

    def config(
        self,
        trace_name: str,
        *,
        metadata: Mapping[str, str] | None = None,
        session_id: str | None = None,
        trace_id: str | None = None,
    ) -> RunnableConfig:
        self.traces.append((trace_name, dict(metadata) if metadata else None, session_id))
        return {"metadata": {"traced": "yes"}}


@pytest.mark.parametrize(
    ("conversation_id", "session"),
    [
        ("0123456789abcdef" * 2, "0123456789abcdef" * 2),
        ("0" * 32, None),
        ("ABCDEF" + "0" * 26, None),
        ("short", None),
        (None, None),
    ],
)
def test_each_message_is_a_trace_of_the_book_and_character_grouped_by_a_valid_conversation_id(
    conversation_id: str | None, session: str | None
) -> None:
    bench = Bench(indexed=False)
    tracing = RecordingTracing()
    chat = CharacterChat(bench.settings, bench.models, bench.prompts, None, bench.options, tracing)

    async def read() -> list[ChatEvent]:
        return [event async for event in chat.reply(bench.book, EMMA, hello(), conversation_id=conversation_id)]

    assert asyncio.run(read()) == text("Hello", ", reader.")
    assert tracing.traces == [("character-chat", {"book.id": str(bench.book.id), "character.position": "1"}, session)]


def test_a_character_knows_the_words_the_page_opened_with() -> None:
    bench = Bench(indexed=False)

    async def talk(opening: tuple[str, ...]) -> str:
        chat = CharacterChat(bench.settings, bench.models, bench.prompts, None, bench.options)
        async for _ in chat.reply(bench.book, EMMA, hello(), opening=opening):
            pass
        return bench.models.streamed[-1][0].content

    told = asyncio.run(talk(("I have too many dresses.", "What have you seen?")))
    silent = asyncio.run(talk(()))

    assert "I have too many dresses.\nWhat have you seen?" in told
    assert "chat.opening" not in silent


# ---- RAG_RERANK=jev: a decision model sorts the passages found ----


def reranked(scores: dict[str, float]) -> tuple[Bench, FakeReranker]:
    bench = Bench()
    bench.options = RagOptions(passages=3, rerank=True)
    reranker = FakeReranker()
    reranker.scores = scores
    bench.reranker = reranker
    return bench, reranker


def test_the_two_passages_the_reranker_likes_best_are_given_for_a_first_message() -> None:
    bench, reranker = reranked({"Rodolphe wrote a letter.": 0.9, "Emma married Charles.": 0.8})

    assert bench.run() == (text("Hello", ", reader."), None)

    system = bench.models.system()
    assert "Rodolphe wrote a letter." in system and "Emma married Charles." in system
    assert "The ball at La Vaubyessard." not in system
    conversation, passages, instructions = reranker.calls[0]
    assert conversation == hello() and len(passages) == 3
    assert instructions[1].startswith("[chat.rerank]") and "passageId=p1" in instructions[1]
    assert "characterName=Emma" in instructions[1]


def test_in_a_conversation_the_reranker_keeps_one_passage_of_each_search_never_twice() -> None:
    bench, reranker = reranked({"Rodolphe wrote a letter.": 0.9, "Emma married Charles.": 0.8})

    bench.run(hello("Who are you?", "I am Emma."))

    system = bench.models.system()
    assert "Rodolphe wrote a letter." in system and "Emma married Charles." in system
    assert "The ball at La Vaubyessard." not in system
    assert len(reranker.calls) == 1 and len(reranker.calls[0][1]) == 3


def test_only_the_last_four_messages_go_to_the_reranker() -> None:
    bench, reranker = reranked({})
    conversation = hello("one", "two", "three", "four", "five", "six")

    bench.run(conversation)

    assert reranker.calls[0][0] == conversation[-4:]


@pytest.mark.parametrize("why", ["failure", "not ready", "not asked"])
def test_without_the_reranker_the_passages_are_those_of_the_search(why: str) -> None:
    plain = Bench()
    plain.options = RagOptions(passages=3)
    plain.run(hello("Who are you?", "I am Emma."))
    bench, reranker = reranked({"Rodolphe wrote a letter.": 0.9})
    if why == "failure":
        reranker.failure = RerankError("down")
    elif why == "not ready":
        reranker.available = False
    else:
        bench.options = RagOptions(passages=3)

    events, failure = bench.run(hello("Who are you?", "I am Emma."))

    assert failure is None and events == text("Hello", ", reader.")
    assert bench.models.system() == plain.models.system()
    assert len(reranker.calls) == (1 if why == "failure" else 0)


def test_a_bill_counts_the_cost_the_reranker_reports() -> None:
    bench, _ = reranked({})
    bill = ChatBill()

    async def read() -> None:
        async for _ in bench.chat().reply(bench.book, EMMA, hello(), bill=bill):
            pass

    asyncio.run(read())

    assert (bill.rerank.input_tokens, bill.rerank_cost) == (800, Decimal("0.0002"))
    assert bill.rerank_model_id == "typesafe/jev-1.16"

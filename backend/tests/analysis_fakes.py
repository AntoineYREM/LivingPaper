"""The pieces of an analysis, in memory: a prompt provider whose prompts name their key (so the simulated model knows which step it is
asked for), books and texts in memory, and a language model that plays the provider (AnalysisFakes in .NET)."""

import asyncio
import inspect
import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from livingpaper.application.books import BookListing
from livingpaper.application.chat_models import ChatMessage, UsageMeter
from livingpaper.domain.book import Book, BookId
from livingpaper.domain.providers import LlmProvider

PROVIDER = LlmProvider("p1", "OpenAI", "https://api.openai.com/v1", "sk-secret-key-123", "gpt-5-nano")
PART_STEPS = ("analysis.readPart", "analysis.readPartSimple")


class KeyedPrompts:
    """ "[analysis.readPart] bookTitle=The Lighthouse passageRanges=": the model routes on the key and reads the variables."""

    def __init__(self) -> None:
        self.failure: Exception | None = None

    def render(self, key: str, variables: Mapping[str, str]) -> str:
        if self.failure is not None:
            raise self.failure
        values = " ".join(f"{name}={value}" for name, value in sorted(variables.items()))
        return f"[{key}] {values}"


class MemoryBooks:
    def __init__(self) -> None:
        self.books: dict[BookId, Book] = {}
        self.saves = 0

    def save(self, book: Book) -> None:
        self.saves += 1
        self.books[book.id] = book

    def get(self, book_id: BookId) -> Book | None:
        return self.books.get(book_id)

    def list(self) -> BookListing:
        return BookListing(list(self.books.values()), [])

    def delete(self, book_id: BookId) -> bool:
        return self.books.pop(book_id, None) is not None


class MemoryTexts:
    def __init__(self) -> None:
        self.texts: dict[BookId, str] = {}

    def save(self, book_id: BookId, text: str) -> None:
        self.texts[book_id] = text

    def read(self, book_id: BookId) -> str | None:
        return self.texts.get(book_id)

    def delete(self, book_id: BookId) -> None:
        self.texts.pop(book_id, None)


class ChosenModel:
    def __init__(self, provider: LlmProvider | None = PROVIDER) -> None:
        self.provider = provider

    def analysis_provider(self) -> LlmProvider | None:
        return self.provider


class ManualClock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, by: timedelta) -> None:
        self.now += by


@dataclass(frozen=True)
class ModelCall:
    step: str
    system: str
    user: str

    @property
    def is_part(self) -> bool:
        return self.step in PART_STEPS


Handler = Callable[[ModelCall, int], str | Awaitable[str]]


def note(name: str, importance: int = 8) -> str:
    return json.dumps(
        {
            "name": name,
            "otherNames": [],
            "role": f"{name} acts.",
            "personality": f"personality of {name}",
            "speech": f"speech of {name}",
            "events": f"events of {name}",
            "importance": importance,
        }
    )


def scene(summary: str, *present: str) -> str:
    return json.dumps({"summary": summary, "present": list(present)})


def part_reply(*names: str) -> str:
    """A part answered like a good model: the characters and one scene."""
    return '{"characters":[' + ",".join(note(name) for name in names) + '],"scenes":[' + scene("A scene happens.", *names) + "]}"


def part_reply_without_scenes(*names: str) -> str:
    return '{"characters":[' + ",".join(note(name) for name in names) + "]}"


def merge_reply(*names: str) -> str:
    return json.dumps({"characters": [{"name": name, "shortDescription": f"{name} is in the story."} for name in names]})


def name_of(system: str) -> str:
    """ "[analysis.characterProfile] bookTitle=T characterName=Argan shortDescription=..." -> "Argan"."""
    start = system.index("characterName=") + len("characterName=")
    return system[start : system.index(" shortDescription=", start)]


def default_reply(call: ModelCall, number: int) -> str:
    """The answers of a model that does what the prompts ask."""
    if call.step == "analysis.characterProfile":
        return f"I am {name_of(call.system)}. My profile."
    return {
        "analysis.readPart": part_reply("Argan", "Toinette"),
        "analysis.readPartSimple": part_reply("Argan", "Toinette"),
        "analysis.mergeCharacters": merge_reply("Argan", "Toinette"),
        "analysis.bookSummary": "France, 1673. A satirical comedy.",
        "analysis.storySummary": "Scene 1. A scene happens. Present: Argan, Toinette.",
        "analysis.plotSummary": "The plot, in short.",
    }.get(call.step, "?")


class ScriptedModels:
    """Plays the provider. The handler answers (or raises) for each call; by default the model answers like a good one. Counts the
    calls and how many ran at the same time, and reports tokens to the meter it is given, like a real client."""

    def __init__(self) -> None:
        self.calls: list[ModelCall] = []
        self.handler: Handler = default_reply
        self.delay = 0.0
        self.running = 0
        self.max_running = 0
        self.retries: list[bool] = []

    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> "ScriptedModels":
        self.retries.append(retry_passing_failures)
        return self

    def calls_of(self, step: str) -> int:
        return sum(1 for call in self.calls if call.step == step)

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        system = next(message.content for message in messages if message.role == "system")
        user = next(message.content for message in messages if message.role == "user")
        call = ModelCall(system[1 : system.index("]")], system, user)
        self.calls.append(call)
        number = self.calls_of(call.step)
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if usage is not None:
                usage.add(100, 20, 50)
            reply = self.handler(call, number)
            return await reply if inspect.isawaitable(reply) else reply
        finally:
            self.running -= 1

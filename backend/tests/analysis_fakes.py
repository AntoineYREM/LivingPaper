"""The pieces of an analysis, in memory: a prompt provider whose prompts name their key (so the simulated model knows which step it is
asked for), books and texts in memory, and a language model that plays the provider (AnalysisFakes in .NET)."""

import asyncio
import inspect
import json
from array import array
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from livingpaper.application.books import BookListing
from livingpaper.application.chat_models import ChatMessage, UsageMeter
from livingpaper.application.passages import (
    BookKey,
    FoundPassage,
    PassageIndexProblem,
    PassageIndexState,
    PassageIndexUnusableError,
    StoredPassage,
)
from livingpaper.domain.book import Book, BookId
from livingpaper.domain.providers import LlmProvider

PROVIDER = LlmProvider("p1", "OpenAI", "https://api.openai.com/v1", "sk-secret-key-123", "gpt-5-nano")
EMBEDDING = LlmProvider("p2", "Ollama", "http://localhost:11434/v1", "", "bge-m3")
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
    def __init__(self, provider: LlmProvider | None = PROVIDER, embedding: LlmProvider | None = None) -> None:
        self.provider = provider
        self.embedding = embedding

    def analysis_provider(self) -> LlmProvider | None:
        return self.provider

    def embedding_provider(self) -> LlmProvider | None:
        return self.embedding

    def chat_provider(self) -> LlmProvider | None:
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


def scenery_reply() -> str:
    landscape = {
        "sky": "lune",
        "horizon": "mer",
        "subject": "phare",
        "companions": ["rocher"],
        "foreground": "vagues",
        "year": 1673,
    }
    characters = [
        {"position": 1, "palette": "rose", "figure": {"chapeau": "nuit", "objet": "fioles"}},
        {"position": 2, "palette": "prairie", "figure": {"chapeau": "coiffe", "objet": "panier"}},
    ]
    return json.dumps({"landscape": landscape, "characters": characters})


def first_words_reply() -> str:
    def words(position: int) -> dict[str, object]:
        return {"role": f"Role {position}", "opening": [f"Hello from {position}.", "And you?"], "questions": ["Why?"]}

    return json.dumps({"characters": [{"position": number, "words": {"en": words(number)}} for number in (1, 2)]})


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
        "book.scenery": scenery_reply(),
        "book.firstWords": first_words_reply(),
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


class MemoryPassageIndex:
    """The index of the passages in memory, with what SqlitePassageIndex checks. problem: what check() reports, and then every
    other call fails as the real index would."""

    def __init__(self) -> None:
        self.passages: dict[BookKey, list[StoredPassage]] = {}
        self.vectors: dict[BookKey, list[list[float]]] = {}
        self.models: dict[BookKey, tuple[str, bool]] = {}
        self.problem: PassageIndexProblem | None = None

    def check(self) -> PassageIndexProblem | None:
        return self.problem

    def _usable(self) -> None:
        if self.problem is not None:
            raise PassageIndexUnusableError("unusable")

    def save_passages(self, book: BookKey, passages: Sequence[StoredPassage]) -> None:
        self._usable()
        self.delete(book)
        if passages:
            self.passages[book] = list(passages)

    def save_vectors(self, book: BookKey, embedding_model: str, vectors: Sequence[Sequence[float]], checked: bool = True) -> None:
        self._usable()
        if len(vectors) != len(self.passages.get(book, [])) or len({len(vector) for vector in vectors}) != 1:
            raise ValueError("There must be one vector for each passage, all of the same size.")
        self.vectors[book] = [list(vector) for vector in vectors]
        self.models[book] = (embedding_model, not checked)

    def mark_checked(self, book: BookKey) -> None:
        self._usable()
        if book in self.models:
            self.models[book] = (self.models[book][0], False)

    def get_vectors(self, book: BookKey) -> list[array]:  # type: ignore[type-arg]
        self._usable()
        return [array("f", vector) for vector in self.vectors.get(book, [])]

    def get_state(self, book: BookKey) -> PassageIndexState | None:
        self._usable()
        if book not in self.passages:
            return None
        model, unchecked = self.models.get(book, (None, False))
        size = len(self.vectors[book][0]) if book in self.vectors else 0
        return PassageIndexState(len(self.passages[book]), model, size, unchecked)

    def get_passages(self, book: BookKey) -> list[StoredPassage]:
        self._usable()
        return list(self.passages.get(book, []))

    def search(self, book: BookKey, query: Sequence[float], count: int) -> list[FoundPassage]:
        self._usable()
        return [FoundPassage(passage, 0.0) for passage in self.passages.get(book, [])[:count]]

    def delete(self, book: BookKey) -> None:
        self._usable()
        self.passages.pop(book, None)
        self.vectors.pop(book, None)
        self.models.pop(book, None)


def vector_of(text: str) -> list[float]:
    """A vector that depends on the text, as a model gives."""
    return [float(len(text) % 7 + 1), 1.0, float(text.count("P") + 1)]


class FakeEmbeddings:
    """Plays a model for vectorization: one vector per text (vector_of), 10 tokens a call. failure: raised by every call from the
    one numbered fail_from (from 1). turned: the vectors point elsewhere, as another model's would."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.failure: Exception | None = None
        self.fail_from = 1
        self.turned = False

    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> "FakeEmbeddings":
        return self

    async def embed(self, texts: list[str], usage: UsageMeter | None = None) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.failure is not None and len(self.calls) >= self.fail_from:
            raise self.failure
        if usage is not None:
            usage.add(10, 0, 0)
        return [[-value for value in vector_of(text)] if self.turned else vector_of(text) for text in texts]

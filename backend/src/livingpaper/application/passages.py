"""The passages of a book: pieces of its text kept with the scenes they belong to, and their vectors (docs/specs/rag.md)."""

import re
from array import array
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from livingpaper.domain.limits import clip


class PassageLimits:
    """What a passage and its vector may hold: what an analysis keeps never goes over, and a file to import that does is refused."""

    # Far above a book that fits in a file that can be imported; it only stops a file made to be heavy to read.
    PASSAGES = 20_000
    SCENES_PER_PASSAGE = 40
    SCENE_LETTERS = 1500
    NAMES_PER_SCENE = 15
    # The largest vector a model for vectorization may give.
    VECTOR_SIZE = 16_384
    # The longest text of a passage (PassageCutter.MaxLength in .NET).
    TEXT = 2000


@dataclass(frozen=True)
class PassageScene:
    summary: str
    present: tuple[str, ...]


@dataclass(frozen=True)
class StoredPassage:
    number: int
    text: str
    scenes: tuple[PassageScene, ...]


@dataclass(frozen=True)
class PassageSet:
    """The passages of a book as they travel in an exported file, with their vectors and the model that made them when there are
    some: embedding_model None and no vector otherwise, else one vector per passage, in their order, all of the same size.
    A vector is an array of 32-bit floats: four bytes a number, as the file and the database keep them."""

    passages: tuple[StoredPassage, ...]
    embedding_model: str | None = None
    vectors: tuple[array, ...] = field(default=())  # type: ignore[type-arg]

    def __repr__(self) -> str:
        return f"PassageSet(passages={len(self.passages)}, vectors={len(self.vectors)}, embedding_model={self.embedding_model!r})"


@dataclass(frozen=True)
class Passage:
    """One passage as the cutter makes it (Passage in .NET). number: from 1, in the order of the book. part: the index (from 0)
    of the part of the analysis it comes from. repeated: the end of the passage before, so that nothing is lost at a cut ("" for
    the first passage of the book). body: what this passage adds. The text is never logged."""

    number: int
    part: int
    repeated: str
    body: str

    @property
    def text(self) -> str:
        """What is searched and read: never longer than PassageLimits.TEXT."""
        return self.body if not self.repeated else f"{self.repeated} {self.body}"

    def __repr__(self) -> str:
        return f"Passage(number={self.number}, part={self.part}, length={len(self.text)})"


class BookShelf(StrEnum):
    """Where a book lives: an example and a book of the library can have the same address, and each keeps its own passages. The
    value is what rag.db writes."""

    LIBRARY = "library"
    EXAMPLES = "examples"


@dataclass(frozen=True)
class BookKey:
    shelf: BookShelf
    id: str


@dataclass(frozen=True)
class FoundPassage:
    """distance: the cosine distance to the vector searched, from 0 (the same direction) to 2 (the opposite one)."""

    passage: StoredPassage
    distance: float


@dataclass(frozen=True)
class PassageIndexState:
    """embedding_model None, and vector_size 0, when the passages have no vectors yet. unchecked: the vectors came with a file and
    are not to be used before they are checked."""

    passages: int
    embedding_model: str | None
    vector_size: int
    unchecked: bool = False


class PassageIndexProblem(StrEnum):
    # SQLite or its vector extension cannot be loaded: some platforms have no binary.
    EXTENSION_MISSING = "ExtensionMissing"
    # The file of the index cannot be read: damaged, written by a later version, or not reachable. It is never removed.
    FILE_UNUSABLE = "FileUnusable"


class PassageIndexUnusableError(Exception):
    """The index cannot be used. The message holds no text of a book."""


class PassageIndex(Protocol):
    """The passages of the books and their vectors, searched by closeness in meaning (docs/specs/rag.md, section 6). The book files
    stay the source of truth for everything else. Every method raises PassageIndexUnusableError when the index cannot be used. The calls
    block (SQLite): async code runs them in a thread."""

    def check(self) -> PassageIndexProblem | None:
        """None when the index can be used here. Otherwise the feature is off, and the chat uses the story of the book."""
        ...

    def save_passages(self, book: BookKey, passages: Sequence[StoredPassage]) -> None:
        """Replaces the passages of the book. They have no vectors until save_vectors: the old ones are removed."""
        ...

    def save_vectors(self, book: BookKey, embedding_model: str, vectors: Sequence[Sequence[float]], checked: bool = True) -> None:
        """One vector for each passage, in the order of their numbers, all of the same size, with the name of the model that made
        them. Replaces earlier vectors. checked False: they came with a file, and the chat does not use them until mark_checked.
        Raises ValueError when they do not match the passages."""
        ...

    def mark_checked(self, book: BookKey) -> None: ...

    def get_vectors(self, book: BookKey) -> list[array]:  # type: ignore[type-arg]
        """In the order of the passages; empty when the book has no vectors."""
        ...

    def get_state(self, book: BookKey) -> PassageIndexState | None:
        """None when the book has no passages."""
        ...

    def get_passages(self, book: BookKey) -> list[StoredPassage]:
        """In the order of their numbers; empty when the book has none."""
        ...

    def search(self, book: BookKey, query: Sequence[float], count: int) -> list[FoundPassage]:
        """The "count" passages of the book closest to the vector, the closest first; empty when the book has no vectors."""
        ...

    def delete(self, book: BookKey) -> None:
        """Removes the passages and the vectors of the book; nothing happens when it has none."""
        ...


class IndexFailure(StrEnum):
    """Why the passages of a book have no vectors. Kept in the book file (indexErrorCode); the interface translates it."""

    # No model for vectorization is chosen, or its key cannot be read.
    NO_MODEL = "NoModel"
    MODEL_UNREACHABLE = "ModelUnreachable"
    KEY_REFUSED = "KeyRefused"
    # The provider refuses to make vectors with this model: it is not an embedding model, most of the time.
    CANNOT_VECTORIZE = "CannotVectorize"
    PROVIDER_ERROR = "ProviderError"
    INVALID_REPLY = "InvalidReply"
    # The file of the passages cannot be written or read.
    INDEX_UNUSABLE = "IndexUnusable"
    UNEXPECTED = "Unexpected"
    # The vectors that came with a file are not those the model chosen makes of the same text.
    VECTORS_DIFFER = "VectorsDiffer"


class PassagesState(StrEnum):
    # The book has no passages: it was analyzed without a model for vectorization.
    MISSING = "Missing"
    # The passages have no vectors yet, or the last try failed.
    NOT_INDEXED = "NotIndexed"
    # The vectors were made by another model than the one chosen.
    OUTDATED = "Outdated"
    INDEXING = "Indexing"
    INDEXED = "Indexed"
    # The vectors came with a file and have not been found to be those of the model chosen.
    UNCHECKED = "Unchecked"
    CHECKING = "Checking"


@dataclass(frozen=True)
class PassagesView:
    """What a book says about its passages. model: the one that made the vectors, if any. done and total: while indexing."""

    state: PassagesState
    passages: int
    model: str | None
    failure: IndexFailure | None
    done: int = 0
    total: int = 0


def same_embedding_model(first: str, second: str) -> bool:
    """Whether two names are those of one embedding model, whose vectors can then be compared: a local server gives "bge-m3" and
    "bge-m3:latest" for the same model."""
    return _untagged(first).casefold() == _untagged(second).casefold()


def _untagged(model: str) -> str:
    name = model.strip()
    return name[: -len(":latest")] if name.casefold().endswith(":latest") else name


# Every kind of line ending, as .NET's ReplaceLineEndings reads them.
LINE_ENDINGS = re.compile("\r\n|[\r\n\f\u0085\u2028\u2029]")

# The scene of a header is told short: the text of the passage is what matters most.
HEADER_SCENE_LETTERS = 200


def text_to_vectorize(passage: StoredPassage) -> str:
    """What is turned into the vector of a passage (docs/specs/rag.md, section 6): the text, under a header that tells which scene
    it belongs to and who is there, so that "she" and "he" can be found by name."""
    if not passage.scenes:
        return passage.text
    scenes = " / ".join(clip(_one_line(scene.summary), HEADER_SCENE_LETTERS) for scene in passage.scenes)
    present: list[str] = []
    for name in (_one_line(name) for scene in passage.scenes for name in scene.present):
        if name.casefold() not in (kept.casefold() for kept in present):
            present.append(name)
    who = f" | Present: {', '.join(present)}" if present else ""
    return f"[Scene: {scenes}{who}]\n{passage.text}"


def _one_line(text: str) -> str:
    return LINE_ENDINGS.sub(" ", text).strip()

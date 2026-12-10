"""The passages of a book: pieces of its text kept with the scenes they belong to, and their vectors (docs/specs/rag.md)."""

from array import array
from dataclasses import dataclass, field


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

"""The passages of a book in the file of an export or of an example (docs/specs/rag.md, section 8): the model that made the vectors
and their size once, then each passage with its scenes and its vector, written as base64 of 32-bit floats (little-endian), about
three times smaller than a list of numbers. Everything read from a file is untrusted: passage_set_from_index checks it."""

import base64
import binascii
import math
import sys
import unicodedata
from array import array
from typing import Any

from livingpaper.application.passages import PassageLimits, PassageScene, PassageSet, StoredPassage
from livingpaper.domain.limits import CharacterLimits, ProviderLimits, text_length


class PassageIndexError(Exception):
    """Something in the passages is not acceptable. The message is the name of the field at fault, never what is written in it."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


def passage_index_from_set(passages: PassageSet, *, with_vectors: bool) -> dict[str, Any]:
    index: dict[str, Any] = {}
    if with_vectors:
        index["model"] = passages.embedding_model
        index["vectorSize"] = len(passages.vectors[0])
    index["passages"] = []
    for position, passage in enumerate(passages.passages):
        written: dict[str, Any] = {
            "number": passage.number,
            "text": passage.text,
            "scenes": [{"summary": scene.summary, "present": list(scene.present)} for scene in passage.scenes],
        }
        if with_vectors:
            written["vector"] = _encode(passages.vectors[position])
        index["passages"].append(written)
    return index


def passage_set_from_index(index: dict[str, Any]) -> PassageSet:
    """The passages of a file, or PassageIndexError with the name of the field at fault."""
    passages = index.get("passages")
    if not isinstance(passages, list) or not passages or len(passages) > PassageLimits.PASSAGES:
        raise PassageIndexError("passageIndex.passages")

    model = index.get("model")
    if model is not None and (
        not isinstance(model, str)
        or not model.strip()
        or text_length(model) > ProviderLimits.MODEL
        or any(unicodedata.category(character) == "Cc" for character in model)
    ):
        raise PassageIndexError("passageIndex.model")

    size = index.get("vectorSize")
    # The size goes with the model: both or neither. Vectors with no model are told at the first of them.
    size_is_wrong = size is not None if model is None else not (isinstance(size, int) and 0 < size <= PassageLimits.VECTOR_SIZE)
    if size_is_wrong and (model is not None or not any(isinstance(p, dict) and p.get("vector") is not None for p in passages)):
        raise PassageIndexError("passageIndex.vectorSize")

    read: list[StoredPassage] = []
    vectors: list[array[float]] = []
    for position, passage in enumerate(passages):
        field = f"passageIndex.passages[{position}]"
        if not isinstance(passage, dict):
            raise PassageIndexError(field)
        if passage.get("number", 0) != position + 1:
            raise PassageIndexError(f"{field}.number")
        text = passage.get("text")
        if not isinstance(text, str) or not text.strip() or text_length(text) > PassageLimits.TEXT:
            raise PassageIndexError(f"{field}.text")
        scenes = _read_scenes(passage.get("scenes"))
        if scenes is None:
            raise PassageIndexError(f"{field}.scenes")
        if model is None:
            if passage.get("vector") is not None:
                raise PassageIndexError(f"{field}.vector")
        else:
            vector = _decode(passage.get("vector"), size) if isinstance(size, int) else None
            if vector is None:
                raise PassageIndexError(f"{field}.vector")
            vectors.append(vector)
        read.append(StoredPassage(position + 1, text, scenes))

    return PassageSet(tuple(read), model, tuple(vectors))


def _read_scenes(scenes: object) -> tuple[PassageScene, ...] | None:
    if not isinstance(scenes, list) or len(scenes) > PassageLimits.SCENES_PER_PASSAGE:
        return None
    read = []
    for scene in scenes:
        if not isinstance(scene, dict):
            return None
        summary, present = scene.get("summary"), scene.get("present")
        if (
            not isinstance(summary, str)
            or not summary.strip()
            or text_length(summary) > PassageLimits.SCENE_LETTERS
            or not isinstance(present, list)
            or len(present) > PassageLimits.NAMES_PER_SCENE
            or any(not isinstance(name, str) or not name.strip() or text_length(name) > CharacterLimits.NAME for name in present)
        ):
            return None
        read.append(PassageScene(summary, tuple(present)))
    return tuple(read)


def _encode(vector: array[float]) -> str:
    little_endian = array("f", vector)
    if sys.byteorder == "big":
        little_endian.byteswap()
    return base64.b64encode(little_endian.tobytes()).decode("ascii")


def _decode(text: object, size: int) -> array[float] | None:
    """None for anything but exactly `size` finite numbers that are not all zeros (such a vector has no direction)."""
    if not isinstance(text, str) or len(text) > (size * 4 + 2) // 3 * 4:
        return None
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return None
    if len(data) != size * 4:
        return None
    vector = array("f")
    vector.frombytes(data)
    if sys.byteorder == "big":
        vector.byteswap()
    if not all(math.isfinite(number) for number in vector) or all(number == 0 for number in vector):
        return None
    return vector

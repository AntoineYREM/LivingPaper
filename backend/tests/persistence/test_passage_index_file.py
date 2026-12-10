"""The passages of a book in the file of an export or of an example (docs/specs/rag.md, section 8)."""

import base64
import struct
from array import array
from collections.abc import Callable
from typing import Any

import pytest

from livingpaper.application.passages import PassageLimits, PassageScene, PassageSet, StoredPassage
from livingpaper.domain.limits import CharacterLimits, ProviderLimits
from livingpaper.persistence.passage_index_file import PassageIndexError, passage_index_from_set, passage_set_from_index


def floats(*numbers: float) -> array:  # type: ignore[type-arg]
    return array("f", numbers)


def b64(*numbers: float) -> str:
    return base64.b64encode(struct.pack(f"<{len(numbers)}f", *numbers)).decode()


def a_set(with_vectors: bool = True) -> PassageSet:
    passages = (
        StoredPassage(1, "Argan counts his bills.", (PassageScene("Argan alone.", ("Argan",)),)),
        StoredPassage(2, "Toinette scolds him.", (PassageScene("Argan and Toinette.", ("Argan", "Toinette")),)),
    )
    if not with_vectors:
        return PassageSet(passages)
    return PassageSet(passages, "bge-m3", (floats(1, 0), floats(0.5, -2)))


def test_vectors_are_written_as_base64_of_little_endian_floats_with_the_model_and_the_size_once() -> None:
    index = passage_index_from_set(a_set(), with_vectors=True)

    assert sorted(index) == ["model", "passages", "vectorSize"]
    assert (index["model"], index["vectorSize"]) == ("bge-m3", 2)
    assert sorted(index["passages"][0]) == ["number", "scenes", "text", "vector"]
    assert index["passages"][0]["vector"] == "AACAPwAAAAA="
    assert sorted(index["passages"][0]["scenes"][0]) == ["present", "summary"]


def test_a_set_read_back_gives_the_same_passages_and_vectors() -> None:
    original = a_set()

    read = passage_set_from_index(passage_index_from_set(original, with_vectors=True))

    assert read.passages == original.passages
    assert read.embedding_model == "bge-m3"
    assert [list(vector) for vector in read.vectors] == [[1.0, 0.0], [0.5, -2.0]]


def test_passages_without_vectors_are_written_and_read_without_model_or_vector() -> None:
    index = passage_index_from_set(a_set(), with_vectors=False)

    assert sorted(index) == ["passages"]
    assert "vector" not in index["passages"][0]
    read = passage_set_from_index(index)
    assert read.embedding_model is None
    assert read.vectors == ()


def scene() -> dict[str, Any]:
    return {"summary": "A scene.", "present": []}


def first(index: dict[str, Any]) -> dict[str, Any]:
    passage: dict[str, Any] = index["passages"][0]
    return passage


def second(index: dict[str, Any]) -> dict[str, Any]:
    passage: dict[str, Any] = index["passages"][1]
    return passage


CASES: list[tuple[str, Callable[[dict[str, Any]], object], str]] = [
    ("noPassage", lambda index: index.update(passages=[]), "passageIndex.passages"),
    ("noList", lambda index: index.pop("passages"), "passageIndex.passages"),
    ("nullPassage", lambda index: index["passages"].__setitem__(0, None), "passageIndex.passages[0]"),
    ("firstNumber", lambda index: first(index).update(number=2), "passageIndex.passages[0].number"),
    ("sameNumber", lambda index: second(index).update(number=1), "passageIndex.passages[1].number"),
    ("noText", lambda index: first(index).pop("text"), "passageIndex.passages[0].text"),
    ("blankText", lambda index: first(index).update(text=" \n "), "passageIndex.passages[0].text"),
    ("longText", lambda index: first(index).update(text="a" * (PassageLimits.TEXT + 1)), "passageIndex.passages[0].text"),
    ("noScenes", lambda index: first(index).pop("scenes"), "passageIndex.passages[0].scenes"),
    (
        "tooManyScenes",
        lambda index: first(index).update(scenes=[scene() for _ in range(PassageLimits.SCENES_PER_PASSAGE + 1)]),
        "passageIndex.passages[0].scenes",
    ),
    ("nullScene", lambda index: first(index)["scenes"].__setitem__(0, None), "passageIndex.passages[0].scenes"),
    ("noSummary", lambda index: first(index)["scenes"][0].update(summary=" "), "passageIndex.passages[0].scenes"),
    (
        "longSummary",
        lambda index: first(index)["scenes"][0].update(summary="a" * (PassageLimits.SCENE_LETTERS + 1)),
        "passageIndex.passages[0].scenes",
    ),
    ("noPresent", lambda index: first(index)["scenes"][0].pop("present"), "passageIndex.passages[0].scenes"),
    (
        "tooManyNames",
        lambda index: first(index)["scenes"][0].update(present=[f"n{n}" for n in range(PassageLimits.NAMES_PER_SCENE + 1)]),
        "passageIndex.passages[0].scenes",
    ),
    ("emptyName", lambda index: first(index)["scenes"][0].update(present=[""]), "passageIndex.passages[0].scenes"),
    (
        "longName",
        lambda index: first(index)["scenes"][0].update(present=["a" * (CharacterLimits.NAME + 1)]),
        "passageIndex.passages[0].scenes",
    ),
    ("emptyModel", lambda index: index.update(model=" "), "passageIndex.model"),
    ("longModel", lambda index: index.update(model="m" * (ProviderLimits.MODEL + 1)), "passageIndex.model"),
    ("controlInModel", lambda index: index.update(model="bge\nm3"), "passageIndex.model"),
    ("vectorsWithoutModel", lambda index: [index.pop("model"), index.pop("vectorSize")], "passageIndex.passages[0].vector"),
    (
        "sizeWithoutModel",
        lambda index: [index.pop("model"), first(index).pop("vector"), second(index).pop("vector")],
        "passageIndex.vectorSize",
    ),
    ("noSize", lambda index: index.pop("vectorSize"), "passageIndex.vectorSize"),
    ("zeroSize", lambda index: index.update(vectorSize=0), "passageIndex.vectorSize"),
    ("hugeSize", lambda index: index.update(vectorSize=PassageLimits.VECTOR_SIZE + 1), "passageIndex.vectorSize"),
    ("missingVector", lambda index: second(index).pop("vector"), "passageIndex.passages[1].vector"),
    ("shortVector", lambda index: second(index).update(vector=b64(1)), "passageIndex.passages[1].vector"),
    ("longVector", lambda index: second(index).update(vector=b64(1, 2, 3)), "passageIndex.passages[1].vector"),
    ("notBase64", lambda index: second(index).update(vector="not base64 !"), "passageIndex.passages[1].vector"),
    ("notANumber", lambda index: second(index).update(vector=b64(float("nan"), 1)), "passageIndex.passages[1].vector"),
    ("infinite", lambda index: second(index).update(vector=b64(float("inf"), 1)), "passageIndex.passages[1].vector"),
    ("allZeros", lambda index: second(index).update(vector=b64(0, 0)), "passageIndex.passages[1].vector"),
]


@pytest.mark.parametrize(("how", "change", "field"), CASES, ids=[case[0] for case in CASES])
def test_each_wrong_thing_is_refused_and_only_the_field_is_named(
    how: str, change: Callable[[dict[str, Any]], object], field: str
) -> None:
    index = passage_index_from_set(a_set(), with_vectors=True)
    change(index)

    with pytest.raises(PassageIndexError) as error:
        passage_set_from_index(index)

    assert error.value.field == field
    assert str(error.value) == field


def test_more_passages_than_the_limit_are_refused() -> None:
    many = PassageSet(tuple(StoredPassage(number, "a", ()) for number in range(1, PassageLimits.PASSAGES + 2)))

    with pytest.raises(PassageIndexError) as error:
        passage_set_from_index(passage_index_from_set(many, with_vectors=False))

    assert error.value.field == "passageIndex.passages"

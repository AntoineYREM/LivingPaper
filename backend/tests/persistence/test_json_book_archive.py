"""The file of an exported book (the .NET JsonBookArchiveTests): the format of a book of the library with its passages, read as
untrusted input with a reason for each refusal."""

import json
from array import array
from typing import Any

from livingpaper.application.book_archive import ExportOmission, ImportRejection
from livingpaper.application.passages import PassageScene, PassageSet, StoredPassage
from livingpaper.domain.book import BookStatus
from livingpaper.persistence.book_file import book_to_document
from livingpaper.persistence.json_book_archive import JsonBookArchive
from tests.samples import EXAMPLES, complete_book

PASSAGES = PassageSet(
    (
        StoredPassage(1, "Argan counts his bills.", (PassageScene("Argan alone.", ("Argan",)),)),
        StoredPassage(2, "Toinette scolds him.", ()),
    ),
    "bge-m3",
    (array("f", [1.0, 0.0]), array("f", [0.5, -2.0])),
)


def encoded(document: dict[str, Any]) -> bytes:
    return json.dumps(document).encode()


def test_an_exported_book_is_read_back_the_same() -> None:
    archive = JsonBookArchive()
    book = complete_book()

    parsed = archive.parse(archive.export(book))

    assert parsed.rejection is None and parsed.passages is None
    assert parsed.book == book


def test_an_export_with_passages_gives_them_back_with_their_vectors() -> None:
    archive = JsonBookArchive()

    exported = archive.export_with_passages(complete_book(), PASSAGES)
    parsed = archive.parse(exported.content)

    assert exported.omitted == ExportOmission.NONE
    assert parsed.passages is not None
    assert parsed.passages.passages == PASSAGES.passages
    assert parsed.passages.embedding_model == "bge-m3"
    assert [list(vector) for vector in parsed.passages.vectors] == [[1.0, 0.0], [0.5, -2.0]]


def test_the_file_is_readable_json_with_accents_written_as_they_are() -> None:
    book = complete_book()
    book.title = "Le Malade imaginaire, comédie"

    content = JsonBookArchive().export(book)

    assert "comédie".encode() in content
    assert content.startswith(b'{\n  "schemaVersion": 4,')


def test_a_file_too_large_to_be_imported_leaves_the_vectors_out_then_the_passages() -> None:
    book = complete_book()
    without = len(JsonBookArchive().export(book))
    with_text = len(JsonBookArchive().export_with_passages(book, PassageSet(PASSAGES.passages)).content)

    no_vectors = JsonBookArchive(max_bytes=with_text).export_with_passages(book, PASSAGES)
    no_passages = JsonBookArchive(max_bytes=without).export_with_passages(book, PASSAGES)

    assert no_vectors.omitted == ExportOmission.VECTORS
    assert b'"vector"' not in no_vectors.content and b'"passages"' in no_vectors.content
    assert no_passages.omitted == ExportOmission.PASSAGES
    assert b"passageIndex" not in no_passages.content


def test_every_example_made_by_dotnet_is_read_with_its_passages_and_vectors() -> None:
    archive = JsonBookArchive()
    for path in sorted(EXAMPLES.glob("*.json")):
        parsed = archive.parse(path.read_bytes())

        assert parsed.rejection is None, (path.name, parsed.rejection, parsed.detail)
        assert parsed.book is not None and parsed.book.status == BookStatus.DONE
        assert parsed.passages is not None and parsed.passages.embedding_model == "bge-m3"
        assert len(parsed.passages.vectors) == len(parsed.passages.passages) > 0


def test_an_empty_file_is_refused() -> None:
    assert JsonBookArchive().parse(b"").rejection == ImportRejection.EMPTY


def test_a_file_larger_than_the_limit_is_refused_before_it_is_read() -> None:
    content = JsonBookArchive().export(complete_book())

    assert JsonBookArchive(max_bytes=len(content) - 1).parse(content).rejection == ImportRejection.TOO_LARGE


def test_a_book_larger_than_a_book_may_be_is_refused_even_when_the_file_fits() -> None:
    content = JsonBookArchive().export_with_passages(complete_book(), PASSAGES).content
    book_alone = len(JsonBookArchive().export(complete_book()))

    assert JsonBookArchive(max_book_bytes=book_alone - 1).parse(content).rejection == ImportRejection.TOO_LARGE
    assert JsonBookArchive(max_book_bytes=book_alone + 10).parse(content).rejection is None


def test_what_is_not_json_for_a_book_is_refused() -> None:
    archive = JsonBookArchive()
    document = book_to_document(complete_book())

    for content in (b"not json", b"[1, 2]", b"null", b'{"schemaVersion": NaN}', encoded({**document, "partsDone": "three"})):
        assert archive.parse(content).rejection == ImportRejection.NOT_JSON, content


def test_a_newer_version_and_an_unknown_one_are_told_apart() -> None:
    archive = JsonBookArchive()
    document = book_to_document(complete_book())

    assert archive.parse(encoded({**document, "schemaVersion": 5})).rejection == ImportRejection.NEWER_VERSION
    assert archive.parse(encoded({**document, "schemaVersion": 0})).rejection == ImportRejection.UNKNOWN_VERSION


def test_an_invalid_field_is_named_never_quoted() -> None:
    archive = JsonBookArchive()
    document = book_to_document(complete_book())

    bad_id = archive.parse(encoded({**document, "id": "Not A Slug"}))
    missing = archive.parse(encoded({key: value for key, value in document.items() if key != "title"}))
    too_long = archive.parse(encoded({**document, "title": "secret " * 1000}))

    assert (bad_id.rejection, bad_id.detail) == (ImportRejection.INVALID, "id")
    assert (missing.rejection, missing.detail) == (ImportRejection.INVALID, "a required field is missing")
    assert too_long.rejection == ImportRejection.INVALID and "secret" not in (too_long.detail or "")


def test_passages_that_break_a_rule_name_their_field() -> None:
    document = json.loads(JsonBookArchive().export_with_passages(complete_book(), PASSAGES).content)
    document["passageIndex"]["passages"][1]["vector"] = "not base64!"

    parsed = JsonBookArchive().parse(encoded(document))

    assert (parsed.rejection, parsed.detail) == (ImportRejection.INVALID, "passageIndex.passages[1].vector")

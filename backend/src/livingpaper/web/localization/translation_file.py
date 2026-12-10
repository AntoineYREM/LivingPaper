"""A translation file (en.json) is a flat object of "key": "text" pairs. Anything else is an error that names the file and
the key and never repeats a text."""

import json
import re

# Letters, digits and underscores, in parts separated by single dots: "home.tagline", "settings.error.name_taken".
KEY_PATTERN = re.compile(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*")


class _Pairs(list[tuple[str, object]]):
    """The pairs of one JSON object, in order, so a key defined twice can be seen (a dict would keep the last one)."""


class TranslationFileError(Exception):
    def __init__(self, file_name: str, key: str | None, problem: str) -> None:
        super().__init__(f"{file_name}: {problem}" if key is None else f"{file_name}, key '{key}': {problem}")
        self.file_name = file_name
        self.key = key
        self.problem = problem


def parse_translation_file(content: str, file_name: str) -> dict[str, str]:
    def refuse_duplicates(pairs: list[tuple[str, object]]) -> _Pairs:
        seen: set[str] = set()
        for key, _ in pairs:
            if key in seen:
                raise TranslationFileError(file_name, key, "the key is defined twice")
            seen.add(key)
        return _Pairs(pairs)

    try:
        document = json.loads(content, object_pairs_hook=refuse_duplicates)
    except json.JSONDecodeError as error:
        # Where it broke, never what the file contains.
        raise TranslationFileError(
            file_name, None, f"the file is not valid JSON (line {error.lineno}, column {error.colno})"
        ) from None

    if not isinstance(document, _Pairs):
        raise TranslationFileError(file_name, None, 'the file must be one object of "key": "text" pairs')

    texts: dict[str, str] = {}
    for key, value in document:
        if not KEY_PATTERN.fullmatch(key):
            raise TranslationFileError(
                file_name, key, "a key is made of letters, digits and underscores, in parts separated by single dots"
            )
        if not isinstance(value, str):
            raise TranslationFileError(
                file_name, key, "the value must be a text (the file is flat: no number, list or nested object)"
            )
        if not value.strip():
            raise TranslationFileError(file_name, key, "the text is empty")
        if "<" in value or ">" in value:
            raise TranslationFileError(file_name, key, "a text is plain text: it cannot contain the characters < and >")
        texts[key] = value
    return texts

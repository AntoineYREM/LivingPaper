"""The translation files of the repository (the same ones the .NET version uses)."""

import ast
import re
from pathlib import Path

import pytest

from livingpaper.domain.template import VARIABLE_PATTERN
from livingpaper.web.config import Settings
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.languages import SUPPORTED_LANGUAGES
from livingpaper.web.localization.translation_file import parse_translation_file

DIRECTORY = Settings().translations_directory
PACKAGE = Path(__file__).resolve().parents[3] / "src" / "livingpaper"


def texts_of(code: str) -> dict[str, str]:
    return parse_translation_file((DIRECTORY / f"{code}.json").read_text(encoding="utf-8"), f"{code}.json")


def test_every_language_file_is_valid_and_loads() -> None:
    catalog = TranslationCatalog.load(DIRECTORY)

    assert catalog.keys_of("en")


def test_every_supported_language_has_its_file_and_every_file_is_a_supported_language() -> None:
    files = sorted(path.stem for path in DIRECTORY.glob("*.json"))

    assert files == sorted(language.code for language in SUPPORTED_LANGUAGES)


@pytest.mark.parametrize("code", [language.code for language in SUPPORTED_LANGUAGES if language.code != "en"])
def test_every_language_has_exactly_the_keys_of_english(code: str) -> None:
    assert sorted(texts_of(code)) == sorted(texts_of("en"))


@pytest.mark.parametrize("code", [language.code for language in SUPPORTED_LANGUAGES if language.code != "en"])
def test_every_text_has_the_same_variables_in_every_language(code: str) -> None:
    english, other = texts_of("en"), texts_of(code)

    for key, text in english.items():
        assert set(VARIABLE_PATTERN.findall(other[key])) == set(VARIABLE_PATTERN.findall(text)), key


def test_every_plural_key_has_its_two_forms() -> None:
    english = texts_of("en")
    for key in english:
        if key.endswith((".one", ".other")):
            stem = key.rsplit(".", 1)[0]
            assert f"{stem}.one" in english, stem
            assert f"{stem}.other" in english, stem


# t("key"), t("key", name=...) and t.plural("key", ...) in the templates.
TEMPLATE_USE = re.compile(r"""\bt(\.plural)?\(\s*["']([A-Za-z0-9_.]+)["']""")


def keys_in_code(source: str) -> list[tuple[str, bool]]:
    """The keys the Python code asks for: t("key"), texts("key"), localizer_of(request)("key") and their .plural(...).
    Read from the syntax tree, so the examples written in docstrings do not count."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        first, function = node.args[0], node.func
        if not isinstance(first, ast.Constant) or not isinstance(first.value, str):
            continue
        if isinstance(function, ast.Attribute) and function.attr == "plural":
            found.append((first.value, True))
        elif (isinstance(function, ast.Name) and function.id in {"t", "texts"}) or isinstance(function, ast.Call):
            found.append((first.value, False))
    return found


def test_every_key_used_in_a_template_or_in_the_code_exists_in_english() -> None:
    english = texts_of("en")
    used = [
        (path.name, key, bool(plural))
        for path in PACKAGE.rglob("*.html")
        for plural, key in TEMPLATE_USE.findall(path.read_text(encoding="utf-8"))
    ]
    used += [
        (path.name, key, plural)
        for path in PACKAGE.rglob("*.py")
        for key, plural in keys_in_code(path.read_text(encoding="utf-8"))
    ]

    missing = [
        f"{file}: {name}"
        for file, key, plural in used
        for name in ([f"{key}.one", f"{key}.other"] if plural else [key])
        if name not in english
    ]

    assert used, "the scan found no key at all"
    assert missing == []

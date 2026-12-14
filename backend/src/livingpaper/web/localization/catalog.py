"""Every text of every language, loaded once when the application starts."""

from collections.abc import Mapping
from pathlib import Path

from livingpaper.web.localization.languages import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES
from livingpaper.web.localization.translation_file import TranslationFileError, parse_translation_file


class TranslationCatalog:
    def __init__(self, by_language: Mapping[str, Mapping[str, str]]) -> None:
        # English is required: it is the fallback of every missing text.
        if DEFAULT_LANGUAGE.code not in by_language:
            raise ValueError(f"The texts of '{DEFAULT_LANGUAGE.code}' are required: it is the fallback language.")
        self._by_language = {language: dict(texts) for language, texts in by_language.items()}
        self._reported: set[str] = set()

    @classmethod
    def load(cls, directory: Path) -> "TranslationCatalog":
        """Reads <code>.json of every supported language. A file that is missing or invalid stops the application at start with
        an error that names it."""
        by_language: dict[str, dict[str, str]] = {}
        for language in SUPPORTED_LANGUAGES:
            file_name = f"{language.code}.json"
            path = directory / file_name
            if not path.is_file():
                raise TranslationFileError(file_name, None, f"the file is missing in {directory}")
            by_language[language.code] = parse_translation_file(path.read_text(encoding="utf-8"), file_name)
        return cls(by_language)

    def get(self, language: str, key: str) -> str | None:
        """The text of a key in exactly this language: the fallback to English is the localizer's job, because it must say so."""
        return self._by_language.get(language, {}).get(key)

    def keys_of(self, language: str) -> frozenset[str]:
        return frozenset(self._by_language.get(language, {}))

    def first_report(self, problem: str) -> bool:
        """True the first time a problem is reported, so a missing text is logged once and not at every request."""
        if problem in self._reported:
            return False
        self._reported.add(problem)
        return True

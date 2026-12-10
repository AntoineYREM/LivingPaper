"""The texts of the interface in the language of a request. In a template it is t: {{ t("home.tagline") }},
{{ t("layout.version", name=..., version=...) }}, {{ t.plural("book.characters", count) }}.
A text is plain text: Jinja2 escapes it, never takes it as HTML."""

import logging

from livingpaper.domain.template import Template
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.languages import DEFAULT_LANGUAGE, find_supported

logger = logging.getLogger(__name__)

# How each language groups the thousands, as .NET writes them with "N0" (ICU): 12,345 and 12 345 (narrow no-break space).
THOUSANDS_SEPARATORS = {"en": ",", "fr": " "}
DECIMAL_SEPARATORS = {"en": ".", "fr": ","}


class Localizer:
    def __init__(self, catalog: TranslationCatalog, language: str) -> None:
        self._catalog = catalog
        found = find_supported(language)
        self.language = found.code if found else DEFAULT_LANGUAGE.code

    def __call__(self, key: str, **values: object) -> str:
        """The text of a key, with its {variables} replaced by the values given by name."""
        text = self._resolve(key)
        return self._replace(key, text, {name: self._to_text(value) for name, value in values.items()}) if values else text

    def plural(self, key: str, count: int, **values: object) -> str:
        """The form "<key>.one" or "<key>.other" for a number, with {count} written the way the language writes numbers.
        English uses "one" for 1; French for 0 and 1."""
        variables = {name: self._to_text(value) for name, value in values.items()}
        variables["count"] = self.format_number(count)
        form = f"{key}.{'one' if self._is_singular(count) else 'other'}"
        return self._replace(form, self._resolve(form), variables)

    def format_number(self, number: int) -> str:
        return f"{number:,}".replace(",", THOUSANDS_SEPARATORS[self.language])

    def _is_singular(self, count: int) -> bool:
        return abs(count) <= 1 if self.language == "fr" else count == 1

    def _to_text(self, value: object) -> str:
        if value is None:
            return ""
        if isinstance(value, float):
            return str(value).replace(".", DECIMAL_SEPARATORS[self.language])
        return str(value)

    def _resolve(self, key: str) -> str:
        """When the language lacks a text, the English one is used and the gap is logged; when no language has it, the key itself
        is shown and an error is logged: nothing is ever missing silently."""
        text = self._catalog.get(self.language, key)
        if text is not None:
            return text
        fallback = DEFAULT_LANGUAGE.code
        english = self._catalog.get(fallback, key) if self.language != fallback else None
        if english is not None:
            if self._catalog.first_report(f"fallback:{self.language}:{key}"):
                logger.warning(
                    "The text '%s' is missing in '%s': the English text is shown. Add it to %s.json.",
                    key,
                    self.language,
                    self.language,
                )
            return english
        if self._catalog.first_report(f"missing:{self.language}:{key}"):
            logger.error(
                "The text '%s' exists in no language (asked in '%s'): the key is shown. Add it to en.json.", key, self.language
            )
        return key

    def _replace(self, key: str, text: str, variables: dict[str, str]) -> str:
        """A variable the caller did not give is a bug of the caller: logged, and the placeholder stays visible."""
        try:
            return Template.parse(text).render(variables)
        except KeyError as error:
            logger.error("The text '%s' ('%s') could not be filled in: %s", key, self.language, error.args[0])
            return text

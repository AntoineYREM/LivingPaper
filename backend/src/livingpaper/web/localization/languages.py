"""The languages of the interface: the ones that have a translation file, the ones the site offers (the LANGUAGES setting),
and which one a visitor gets."""

from dataclasses import dataclass


@dataclass(frozen=True)
class LanguageInfo:
    code: str
    # The name of the language as its speakers write it ("Français"): never translated.
    native_name: str


# English is first: it is the source of every translation and the fallback. Adding a language: add it here, copy en.json to
# <code>.json and translate it (see CONTRIBUTING.md).
SUPPORTED_LANGUAGES = (LanguageInfo("en", "English"), LanguageInfo("fr", "Français"))
DEFAULT_LANGUAGE = SUPPORTED_LANGUAGES[0]

# A browser sends a few hundred bytes. Anything longer is read only up to here, so a hostile header costs nothing.
MAX_HEADER_LENGTH = 2048


def find_supported(code: str | None) -> LanguageInfo | None:
    """The exact code of a language, whatever its case and the spaces around ("fr", " FR "). A regional variant ("fr-FR") is
    not one: the browser's list is read by resolve_language, which understands variants."""
    wanted = (code or "").strip().lower()
    return next((language for language in SUPPORTED_LANGUAGES if language.code == wanted), None)


@dataclass(frozen=True)
class OfferedLanguages:
    """The languages the site offers right now. English alone by default: the texts written by the analysis are in English, and a
    French page around them reads as a mix of two languages (PAPER-57)."""

    languages: tuple[LanguageInfo, ...]

    @classmethod
    def parse(cls, setting: str | None) -> "OfferedLanguages":
        """English is always offered, and first. A language with no file stops the application at start, so a typo is seen."""
        offered = [DEFAULT_LANGUAGE]
        for part in (setting or "").split(","):
            code = part.strip()
            if not code:
                continue
            language = find_supported(code)
            if language is None:
                known = ", ".join(candidate.code for candidate in SUPPORTED_LANGUAGES)
                raise ValueError(
                    f"The setting LANGUAGES holds the language '{code}', which has no translation file. Known languages: {known}."
                )
            if language not in offered:
                offered.append(language)
        return cls(tuple(offered))

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(language.code for language in self.languages)

    @property
    def can_switch(self) -> bool:
        """With one language there is nothing to switch to: the switch is not shown."""
        return len(self.languages) > 1

    def find(self, code: str | None) -> LanguageInfo | None:
        language = find_supported(code)
        return language if language in self.languages else None


def resolve_language(cookie: str | None, accept_language: str | None, offered: OfferedLanguages) -> str:
    """The language the visitor chose (the cookie), else the first one of their browser's list that we offer (Accept-Language,
    regional variants included: "fr-CA" is French), else English."""
    chosen = offered.find(cookie)
    if chosen is not None:
        return chosen.code
    return _from_browser(accept_language, offered) or DEFAULT_LANGUAGE.code


def _from_browser(header: str | None, offered: OfferedLanguages) -> str | None:
    if not header or not header.strip():
        return None
    candidates: list[tuple[float, int, str]] = []
    for position, entry in enumerate(header[:MAX_HEADER_LENGTH].split(",")):
        read = _read_entry(entry)
        if read is None:
            continue
        tag, quality = read
        language = offered.find(tag.split("-")[0])
        if language is not None:
            candidates.append((-quality, position, language.code))
    return min(candidates)[2] if candidates else None


def _read_entry(entry: str) -> tuple[str, float] | None:
    """ "fr-CA;q=0.8" is the tag "fr-CA" with a quality of 0.8; without quality it is 1. An entry the browser refuses (q=0), a
    wildcard and anything unreadable give nothing."""
    parts = entry.split(";")
    tag = parts[0].strip()
    if not tag or tag == "*":
        return None
    quality = 1.0
    for parameter in (part.strip() for part in parts[1:]):
        if parameter.lower().startswith("q="):
            try:
                quality = float(parameter[2:])
            except ValueError:
                return None
            if not 0 < quality <= 1:
                return None
    return tag, quality

"""The longest text accepted for each field. The analysis cuts what the AI writes to these lengths: a long-winded model would
otherwise make the next step fail, and a book file stays small and safe to import.

Lengths are counted in UTF-16 code units, as .NET counts them (an emoji counts twice): a file one version accepts, the other
accepts too."""


class BookLimits:
    TITLE = 300
    FILE_NAME = 255
    ERROR_DETAIL = 500
    PROVIDER_NAME = 200
    MODEL_NAME = 200
    # The merge prompt asks for 10 characters by default ({maxCharacters}); this is only a safety net.
    MAX_CHARACTERS = 50
    MAX_TRANSLATIONS = 10


class CharacterLimits:
    NAME = 100
    SHORT_DESCRIPTION = 600
    SUMMARY = 500
    CHAT_PROFILE = 4000
    # The same texts in another language, often longer than in English.
    TRANSLATED_SUMMARY = 800
    TRANSLATED_DESCRIPTION = 900
    # The story of the book, scene by scene: at most 3000 words (about 7 letters a word with the names and spaces), with room.
    STORY_SUMMARY = 24000
    # The short summary of the plot: about 500 words, with room to spare.
    PLOT_SUMMARY = 5000


def text_length(text: str) -> int:
    """The length of a text as .NET counts it: in UTF-16 code units."""
    return len(text.encode("utf-16-le")) // 2


def clip(text: str, maximum: int) -> str:
    """Cuts after the last whole word that fits, so the text never ends in the middle of a word."""
    if text_length(text) <= maximum:
        return text
    units = text.encode("utf-16-le")
    # The last space among the first `maximum` units; a cut inside a word when there is none (or only at the very start).
    last_space = max((index for index in range(maximum) if units[2 * index : 2 * index + 2] == b" \x00"), default=-1)
    end = last_space if last_space > 0 else maximum
    # A character cut in two (half of an emoji) is dropped rather than kept broken.
    return units[: 2 * end].decode("utf-16-le", errors="ignore").rstrip()


class ProviderLimits:
    """The longest values of a provider and of a model (LlmProviderLimits in .NET)."""

    NAME = 100
    BASE_URL = 2048
    API_KEY = 500
    MODEL = 200
    MAX_PROVIDERS = 20
    MAX_MODELS = 100

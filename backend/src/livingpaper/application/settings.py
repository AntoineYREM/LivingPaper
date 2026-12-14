"""Where the providers, the kept models and their choices are kept, and what protects the keys: the ports, and the presets the
settings page proposes."""

from dataclasses import dataclass
from typing import Protocol

from livingpaper.domain.providers import LlmSettings


class SecretProtector(Protocol):
    """Encrypts the API keys before they are written to disk, and decrypts them when the application needs them. The protected
    text is safe to store in settings.json; it is only useful to the application that has the encryption key."""

    def protect(self, secret: str) -> str: ...

    def unprotect(self, protected_text: str) -> str | None:
        """None when the text is not something this application protected, was altered, or was protected with a key that is gone
        (a key saved by the .NET version, for one: it must be entered again)."""
        ...


class SettingsFileError(Exception):
    """The settings file cannot be used. The message names the file and says what is wrong; it never holds a key, an address or any
    other value from the file, so it can be logged and shown."""

    def __init__(self, file_name: str, problem: str) -> None:
        super().__init__(f"{file_name}: {problem}")
        self.file_name = file_name
        self.problem = problem


class SettingsRepository(Protocol):
    def load(self) -> LlmSettings:
        """Empty settings when nothing was ever saved. Raises SettingsFileError when the file exists but cannot be used: it is
        never replaced by empty settings, which would silently lose the user's models and keys."""
        ...

    def save(self, settings: LlmSettings) -> None: ...


@dataclass(frozen=True)
class ProviderPreset:
    """A provider the settings page proposes, so that the user pastes a key and nothing else. asks_address: the address is shown
    and can be changed (a server of one's own). Only providers that were tested are named."""

    id: str
    name: str
    base_url: str
    needs_key: bool
    asks_name: bool
    asks_address: bool


OPENROUTER = ProviderPreset("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", True, False, False)
OPENAI = ProviderPreset("openai", "OpenAI", "https://api.openai.com/v1", True, False, False)
OLLAMA = ProviderPreset("ollama", "Ollama", "http://localhost:11434/v1", False, False, True)
OTHER = ProviderPreset("other", "Other", "", False, True, True)
PRESETS = (OPENROUTER, OPENAI, OLLAMA, OTHER)


def find_preset(preset_id: str | None) -> ProviderPreset | None:
    return next((preset for preset in PRESETS if preset.id == preset_id), None)


def preset_at(base_url: str | None) -> ProviderPreset | None:
    """The preset that has this address (a final slash left aside), or None."""
    address = (base_url or "").strip().rstrip("/").upper()
    return next((preset for preset in PRESETS if preset.base_url and preset.base_url.upper() == address), None)

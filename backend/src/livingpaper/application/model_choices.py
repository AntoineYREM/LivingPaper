"""Whether a model is chosen for each use: the pages say so before anything is tried."""

from typing import Protocol

from livingpaper.application.settings import SettingsFileError
from livingpaper.application.settings_service import SettingsService


class ModelChoices(Protocol):
    def analysis_enabled(self) -> bool:
        """A usable model is chosen to analyze books. False when it cannot be told (the settings file is wrong)."""
        ...

    def chat_available(self) -> bool:
        """A usable model is chosen to chat with the characters."""
        ...


class NoModelChosen:
    def analysis_enabled(self) -> bool:
        return False

    def chat_available(self) -> bool:
        return False


class SettingsModelChoices:
    """The answer of the settings. A settings file that cannot be used means nothing is chosen: the settings page says why."""

    def __init__(self, settings: SettingsService) -> None:
        self.settings = settings

    def analysis_enabled(self) -> bool:
        try:
            return self.settings.get().is_analysis_enabled
        except SettingsFileError:
            return False

    def chat_available(self) -> bool:
        try:
            return self.settings.get().is_chat_enabled
        except SettingsFileError:
            return False

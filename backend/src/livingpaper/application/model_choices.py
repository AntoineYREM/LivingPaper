"""Whether a model is chosen for each use: the pages say so before anything is tried. The settings (PAPER-120) give the real
answer; until then nothing is chosen."""

from typing import Protocol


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

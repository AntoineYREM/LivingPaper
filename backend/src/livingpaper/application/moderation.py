"""The kill switch of platform mode: each visitor message is judged before the character answers.

Only seriously harmful categories block. Other flags are answered normally. A failed call lets the message through.
The judgement is free and never counts in the budgets. The text of a message is never logged."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from livingpaper.application.settings import OPENAI, preset_at
from livingpaper.domain.providers import LlmSettings

# Names of the installed openai package (openai.types.moderation.Categories).
BLOCKING_CATEGORIES = frozenset(
    {
        "self-harm",
        "self-harm/intent",
        "self-harm/instructions",
        "sexual/minors",
        "harassment/threatening",
        "hate/threatening",
    }
)


@dataclass(frozen=True)
class Judgement:
    blocked: bool
    categories: tuple[str, ...]
    failed: bool = False


class Moderator(Protocol):
    def ready(self) -> bool:
        """True when a key is available so visitor messages can be judged."""
        ...

    async def judge(self, text: str) -> Judgement:
        """Judge one user message. A failure is failed=True and blocked=False."""
        ...

    async def judge_many(self, texts: Sequence[str]) -> tuple[Judgement, ...]:
        """Judge several user messages in one call. One judgement per text, in the same order."""
        ...


def flagged_blocking(categories: Mapping[str, object]) -> tuple[str, ...]:
    names = [name for name, flagged in categories.items() if flagged is True and name in BLOCKING_CATEGORIES]
    return tuple(sorted(names))


def blocks(categories: Mapping[str, object]) -> bool:
    return bool(flagged_blocking(categories))


def openai_moderation_key(settings: LlmSettings) -> str | None:
    """The key of a provider connected at the OpenAI address of the settings page. None when there is none."""
    for account in settings.accounts:
        if account.id in settings.unreadable_account_ids:
            continue
        preset = preset_at(account.base_url)
        if preset is not None and preset.id == OPENAI.id and account.api_key.strip():
            return account.api_key.strip()
    return None

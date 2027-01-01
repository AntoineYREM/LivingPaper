"""The second sort of the passages found (RAG_RERANK=jev, decision record 0015): a decision model says, for each of them, how likely
it is to hold what answers the last message. It only sorts what the vector search found."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from livingpaper.application.chat_models import ChatMessage
from livingpaper.application.settings import OPENROUTER, preset_at
from livingpaper.domain.providers import LlmSettings


@dataclass(frozen=True)
class Ranking:
    """scores: one a passage, in their order, the higher the better; -1 for a passage the model did not judge. cost: what the
    provider says the call cost, in dollars."""

    scores: list[float]
    model_id: str
    input_tokens: int
    cost: Decimal


class RerankError(Exception):
    """The passages could not be sorted. The message never holds a text or a key."""


def openrouter_key(settings: LlmSettings) -> str | None:
    """The key of a provider connected at the OpenRouter address of the settings page. None when there is none."""
    for account in settings.accounts:
        if account.id in settings.unreadable_account_ids:
            continue
        preset = preset_at(account.base_url)
        if preset is not None and preset.id == OPENROUTER.id and account.api_key.strip():
            return account.api_key.strip()
    return None


class PassageReranker(Protocol):
    def ready(self) -> bool:
        """False when there is no key to call it with."""
        ...

    async def rank(self, conversation: list[ChatMessage], passages: list[str], instructions: list[str]) -> Ranking:
        """instructions: the question asked about each passage, which it names p0, p1... Raises RerankError."""
        ...

"""Sorts passages with a decision model, Jev, through OpenRouter's Decisions API (decision record 0015). This is not the chat
API: the model returns a probability for each question and writes no text. Tests replace the transport.

No redirect is followed: a 302 would otherwise send the key elsewhere. The key and the texts never go to the logs."""

from collections.abc import Callable
from decimal import Decimal

import httpx2

from livingpaper.application.chat_models import ChatMessage
from livingpaper.application.reranking import Ranking, RerankError

DECISIONS_URL = "https://openrouter.ai/api/v1/decisions"
MODEL = "typesafe/jev-1.16"


class OpenRouterReranker:
    def __init__(
        self,
        key_of: Callable[[], str | None],
        timeout: float = 10.0,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.key_of = key_of
        self.timeout = timeout
        self.transport = transport

    def ready(self) -> bool:
        return bool((self.key_of() or "").strip())

    async def rank(self, conversation: list[ChatMessage], passages: list[str], instructions: list[str]) -> Ranking:
        key = (self.key_of() or "").strip()
        if not key:
            raise RerankError("No OpenRouter key.")
        names = [f"p{place}" for place in range(len(passages))]
        body = {
            "model": MODEL,
            "state": {
                "conversation": [{"role": message.role, "content": message.content} for message in conversation],
                "passages": dict(zip(names, passages, strict=True)),
            },
            "questions": {
                name: {"type": "noul", "instructions": question} for name, question in zip(names, instructions, strict=True)
            },
        }
        try:
            async with httpx2.AsyncClient(
                timeout=httpx2.Timeout(self.timeout, connect=5.0), follow_redirects=False, transport=self.transport
            ) as client:
                response = await client.post(DECISIONS_URL, headers={"Authorization": f"Bearer {key}"}, json=body)
        except httpx2.HTTPError as error:
            raise RerankError(type(error).__name__) from None
        if not response.is_success:
            raise RerankError(f"HTTP {response.status_code}")
        try:
            return _ranking(response.json(), names)
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
            raise RerankError("The answer cannot be read.") from None


def _ranking(reply: dict[str, object], names: list[str]) -> Ranking:
    if reply.get("truncated"):
        raise ValueError("Only the beginning of the passages was read.")
    answers: dict[str, dict[str, object]] = reply["answers"]  # type: ignore[assignment]
    usage: dict[str, object] = reply["usage"]  # type: ignore[assignment]
    scores = [_score(answers.get(name)) for name in names]
    if all(score < 0 for score in scores):
        raise ValueError("No passage was judged.")
    tokens = int(usage["input_tokens"])  # type: ignore[call-overload]
    cost = Decimal(str(usage.get("cost") or 0))
    if tokens < 0 or not cost.is_finite() or cost < 0:
        raise ValueError("The usage is not possible.")
    return Ranking(scores, MODEL, tokens, cost)


def _score(answer: dict[str, object] | None) -> float:
    """A refusal or a missing answer is "not judged", never a "no"."""
    if not answer or answer.get("type") != "noul":
        return -1.0
    value = float(answer["noul"])  # type: ignore[arg-type]
    if not 0.0 <= value <= 1.0:
        raise ValueError("A probability is between 0 and 1.")
    return value

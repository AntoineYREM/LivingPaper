"""Judges a visitor message with the OpenAI moderation endpoint. Tests replace the transport: no test calls OpenAI.

No redirect is followed: a 302 would otherwise send the key elsewhere. The key and the text never go to the logs."""

import logging
from collections.abc import Callable

import httpx2

from livingpaper.application.moderation import Judgement, flagged_blocking

logger = logging.getLogger(__name__)

MODERATIONS_URL = "https://api.openai.com/v1/moderations"
MODEL = "omni-moderation-latest"


class OpenAiModeration:
    def __init__(
        self,
        key_of: Callable[[], str | None],
        timeout: float = 10.0,
        transport: httpx2.AsyncBaseTransport | None = None,
        url: str = MODERATIONS_URL,
    ) -> None:
        self.key_of = key_of
        self.timeout = timeout
        self.transport = transport
        self.url = url

    def ready(self) -> bool:
        key = self.key_of()
        return bool(key and key.strip())

    async def judge(self, text: str) -> Judgement:
        key = (self.key_of() or "").strip()
        if not key:
            logger.warning("A moderation call was skipped: no OpenAI key.")
            return Judgement(blocked=False, categories=(), failed=True)
        try:
            async with httpx2.AsyncClient(
                timeout=httpx2.Timeout(self.timeout, connect=5.0), follow_redirects=False, transport=self.transport
            ) as client:
                response = await client.post(
                    self.url,
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={"model": MODEL, "input": text},
                )
        except httpx2.HTTPError as error:
            logger.warning("A moderation call failed: %s.", type(error).__name__)
            return Judgement(blocked=False, categories=(), failed=True)
        if not response.is_success:
            logger.warning("A moderation call failed: HTTP %s.", response.status_code)
            return Judgement(blocked=False, categories=(), failed=True)
        try:
            body = response.json()
        except ValueError:
            logger.warning("A moderation call failed: the reply was not JSON.")
            return Judgement(blocked=False, categories=(), failed=True)
        categories = _categories_of(body)
        if categories is None:
            logger.warning("A moderation call failed: the reply had no categories.")
            return Judgement(blocked=False, categories=(), failed=True)
        blocking = flagged_blocking(categories)
        return Judgement(blocked=bool(blocking), categories=blocking, failed=False)


def _categories_of(body: object) -> dict[str, object] | None:
    if not isinstance(body, dict):
        return None
    results = body.get("results")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return None
    categories = results[0].get("categories")
    if not isinstance(categories, dict):
        return None
    return {str(name): value for name, value in categories.items()}

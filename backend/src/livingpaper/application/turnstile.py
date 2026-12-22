"""Cloudflare Turnstile, checked on the server. Faked in tests: no test calls Cloudflare."""

from typing import Protocol


class Turnstile(Protocol):
    async def verify(self, token: str, ip: str) -> bool:
        """True when Cloudflare accepts the token. A missing or refused token is False."""
        ...

"""Checks a Turnstile token with Cloudflare. Tests replace this port: they never call the real service."""

import httpx2

VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


class CloudflareTurnstile:
    def __init__(self, secret: str, timeout: float = 10.0, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self.secret = secret
        self.timeout = timeout
        self.transport = transport

    async def verify(self, token: str, ip: str) -> bool:
        if not token.strip():
            return False
        try:
            async with httpx2.AsyncClient(
                timeout=httpx2.Timeout(self.timeout, connect=5.0), follow_redirects=False, transport=self.transport
            ) as client:
                response = await client.post(VERIFY_URL, data={"secret": self.secret, "response": token, "remoteip": ip})
        except httpx2.HTTPError:
            return False
        if not response.is_success:
            return False
        try:
            body = response.json()
        except ValueError:
            return False
        return isinstance(body, dict) and body.get("success") is True

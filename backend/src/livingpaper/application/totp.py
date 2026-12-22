"""TOTP (RFC 6238): a 6-digit code from a shared secret, 30-second steps, HMAC-SHA1, as authenticator apps expect."""

import base64
import hashlib
import hmac
import secrets
import struct
from datetime import UTC, datetime
from urllib.parse import quote

STEP_SECONDS = 30
DIGITS = 6
WINDOW = 1


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def provisioning_uri(secret: str, email: str, issuer: str = "LivingPaper") -> str:
    label = quote(f"{issuer}:{email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&digits={DIGITS}&period={STEP_SECONDS}"


def totp_code(secret: str, now: datetime | None = None) -> str:
    instant = now or datetime.now(UTC)
    return _code_at(secret, _step(instant))


def matching_step(secret: str, code: str, now: datetime, last_step: int | None) -> int | None:
    """The time step of a valid code that was not already used, or None."""
    digits = "".join(code.split())
    if len(digits) != DIGITS or not digits.isascii() or not digits.isdigit():
        return None
    current = _step(now)
    for step in range(current - WINDOW, current + WINDOW + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(_code_at(secret, step), digits):
            return step
    return None


def _step(now: datetime) -> int:
    instant = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    return int(instant.timestamp()) // STEP_SECONDS


def _code_at(secret: str, step: int) -> str:
    padded = secret + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{number % (10**DIGITS):0{DIGITS}d}"

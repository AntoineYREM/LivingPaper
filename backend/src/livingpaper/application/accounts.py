"""The ports of the admin account, the sessions and the sign-in locks."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class AdminAccount:
    email: str
    password_hash: str
    totp_secret: str
    last_totp_step: int | None
    recovery_hashes: tuple[str, ...]


@dataclass(frozen=True)
class AdminSession:
    id_hash: str
    expires_at: datetime


class PasswordHasher(Protocol):
    def hash(self, secret: str) -> str: ...

    def verify(self, hashed: str, secret: str) -> bool: ...


class SecretBox(Protocol):
    def protect(self, secret: str) -> str: ...

    def unprotect(self, protected_text: str) -> str | None: ...


class AdminStore(Protocol):
    def get(self) -> AdminAccount | None: ...

    def save_new(self, account: AdminAccount) -> None: ...

    def replace_password(self, password_hash: str) -> None: ...

    def set_last_totp_step(self, step: int) -> None: ...

    def consume_recovery(self, code_hash: str) -> bool: ...

    def recovery_hashes(self) -> tuple[str, ...]: ...

    def create_session(self, id_hash: str, expires_at: datetime) -> None: ...

    def get_session(self, id_hash: str) -> AdminSession | None: ...

    def delete_session(self, id_hash: str) -> None: ...

    def delete_all_sessions(self) -> None: ...

    def session_hashes(self) -> tuple[str, ...]: ...

    def is_locked(self, kind: str, key: str, now: datetime) -> bool: ...

    def record_failure(self, kind: str, key: str, now: datetime) -> None: ...

    def clear_failures(self, kind: str, key: str) -> None: ...

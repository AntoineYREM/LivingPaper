"""The ports of teacher requests, accounts and sessions."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class TeacherRequest:
    id: str
    name: str
    email: str
    school: str
    language: str
    created_at: datetime


@dataclass(frozen=True)
class TeacherAccount:
    id: str
    name: str
    email: str
    school: str
    password_hash: str
    language: str
    disabled: bool
    created_at: datetime


@dataclass(frozen=True)
class TeacherSession:
    id_hash: str
    teacher_id: str
    expires_at: datetime


class TeacherStore(Protocol):
    def add_request(self, request: TeacherRequest) -> None: ...

    def list_requests(self) -> tuple[TeacherRequest, ...]: ...

    def get_request(self, request_id: str) -> TeacherRequest | None: ...

    def request_by_email(self, email: str) -> TeacherRequest | None: ...

    def delete_request(self, request_id: str) -> bool:
        """False when it was already gone: of two clicks, only one is told True."""
        ...

    def add_account(self, account: TeacherAccount) -> None: ...

    def list_accounts(self) -> tuple[TeacherAccount, ...]: ...

    def get_account(self, teacher_id: str) -> TeacherAccount | None: ...

    def account_by_email(self, email: str) -> TeacherAccount | None: ...

    def replace_account(self, account: TeacherAccount) -> None: ...

    def delete_account(self, teacher_id: str) -> None:
        """The account, with its sessions and what is left of its classes."""
        ...

    def create_session(self, session: TeacherSession) -> None: ...

    def get_session(self, id_hash: str) -> TeacherSession | None: ...

    def delete_session(self, id_hash: str) -> None: ...

    def delete_sessions_of(self, teacher_id: str) -> None: ...

    def is_locked(self, kind: str, key: str, now: datetime) -> bool: ...

    def record_failure(self, kind: str, key: str, now: datetime) -> None: ...

    def clear_failures(self, kind: str, key: str) -> None: ...

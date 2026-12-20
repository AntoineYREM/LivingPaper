"""The ports of the e-mails and of the single-use links."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


class MailError(Exception):
    """An e-mail cannot be sent: a refused address or name, or e-mails that are off."""


@dataclass(frozen=True)
class OutgoingMail:
    to: str
    subject: str
    body: str


@dataclass(frozen=True)
class LinkTokenRecord:
    token_hash: str
    purpose: str
    person: str
    expires_at: datetime
    used: bool


@dataclass(frozen=True)
class ConsumeResult:
    status: str
    purpose: str | None = None
    person: str | None = None


class EmailSender(Protocol):
    def send(self, mail: OutgoingMail) -> None: ...


class OffMailer:
    def send(self, mail: OutgoingMail) -> None:
        raise MailError("E-mails are off.")


class LinkTokenStore(Protocol):
    def replace(self, purpose: str, person: str, token_hash: str, expires_at: datetime) -> None: ...

    def consume(self, token_hash: str, now: datetime) -> ConsumeResult: ...

    def inspect(self, token_hash: str, now: datetime) -> ConsumeResult: ...


class MailTexts(Protocol):
    def text(self, language: str, key: str) -> str: ...

"""Fakes of the e-mail ports, written by hand."""

from datetime import datetime

from livingpaper.application.mail import ConsumeResult, LinkTokenRecord, OutgoingMail


class FrozenClock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def set(self, now: datetime) -> None:
        self._now = now


class RecordingMailer:
    def __init__(self) -> None:
        self.sent: list[OutgoingMail] = []

    def send(self, mail: OutgoingMail) -> None:
        self.sent.append(mail)


class MemoryLinkTokens:
    def __init__(self) -> None:
        self.rows: dict[str, LinkTokenRecord] = {}

    def replace(self, purpose: str, person: str, token_hash: str, expires_at: datetime) -> None:
        for stored_hash, row in list(self.rows.items()):
            if row.purpose == purpose and row.person == person and not row.used:
                self.rows[stored_hash] = LinkTokenRecord(row.token_hash, row.purpose, row.person, row.expires_at, True)
        self.rows[token_hash] = LinkTokenRecord(token_hash, purpose, person, expires_at, False)

    def consume(self, token_hash: str, now: datetime) -> ConsumeResult:
        row = self.rows.get(token_hash)
        if row is None:
            return ConsumeResult("unknown")
        if row.used:
            return ConsumeResult("used", row.purpose, row.person)
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=now.tzinfo)
        if expires <= now:
            return ConsumeResult("expired", row.purpose, row.person)
        self.rows[token_hash] = LinkTokenRecord(row.token_hash, row.purpose, row.person, row.expires_at, True)
        return ConsumeResult("ok", row.purpose, row.person)

    def inspect(self, token_hash: str, now: datetime) -> ConsumeResult:
        row = self.rows.get(token_hash)
        if row is None:
            return ConsumeResult("unknown")
        if row.used:
            return ConsumeResult("used", row.purpose, row.person)
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=now.tzinfo)
        if expires <= now:
            return ConsumeResult("expired", row.purpose, row.person)
        return ConsumeResult("ok", row.purpose, row.person)

    def hashes(self) -> tuple[str, ...]:
        return tuple(self.rows)

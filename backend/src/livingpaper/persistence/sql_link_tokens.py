"""Single-use e-mail link tokens in the database: only a hash is stored."""

from datetime import UTC, datetime
from typing import cast

from sqlalchemy import CursorResult, text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.mail import ConsumeResult, LinkTokenRecord


class SqlLinkTokens:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def replace(self, purpose: str, person: str, token_hash: str, expires_at: datetime) -> None:
        with self._sessions() as session:
            session.execute(
                text("UPDATE email_link_token SET used = :used WHERE purpose = :purpose AND person = :person AND used = :open"),
                {"used": True, "purpose": purpose, "person": person, "open": False},
            )
            session.execute(
                text(
                    "INSERT INTO email_link_token (token_hash, purpose, person, expires_at, used) "
                    "VALUES (:token_hash, :purpose, :person, :expires_at, :used)"
                ),
                {
                    "token_hash": token_hash,
                    "purpose": purpose,
                    "person": person,
                    "expires_at": _store(expires_at),
                    "used": False,
                },
            )
            session.commit()

    def consume(self, token_hash: str, now: datetime) -> ConsumeResult:
        with self._sessions() as session:
            row = _row(session, token_hash)
            if row is None:
                return ConsumeResult("unknown")
            if row.used:
                return ConsumeResult("used", row.purpose, row.person)
            if _aware(row.expires_at) <= _aware(now):
                return ConsumeResult("expired", row.purpose, row.person)
            result = cast(
                CursorResult[object],
                session.execute(
                    text(
                        "UPDATE email_link_token SET used = :used "
                        "WHERE token_hash = :token_hash AND used = :open AND expires_at > :now"
                    ),
                    {"used": True, "token_hash": token_hash, "open": False, "now": _store(now)},
                ),
            )
            session.commit()
            if result.rowcount == 1:
                return ConsumeResult("ok", row.purpose, row.person)
            again = _row(session, token_hash)
            if again is None:
                return ConsumeResult("unknown")
            if again.used:
                return ConsumeResult("used", again.purpose, again.person)
            return ConsumeResult("expired", again.purpose, again.person)

    def inspect(self, token_hash: str, now: datetime) -> ConsumeResult:
        with self._sessions() as session:
            row = _row(session, token_hash)
        if row is None:
            return ConsumeResult("unknown")
        if row.used:
            return ConsumeResult("used", row.purpose, row.person)
        if _aware(row.expires_at) <= _aware(now):
            return ConsumeResult("expired", row.purpose, row.person)
        return ConsumeResult("ok", row.purpose, row.person)


def _row(session: Session, token_hash: str) -> LinkTokenRecord | None:
    found = session.execute(
        text("SELECT token_hash, purpose, person, expires_at, used FROM email_link_token WHERE token_hash = :token_hash"),
        {"token_hash": token_hash},
    ).first()
    if found is None:
        return None
    return LinkTokenRecord(found[0], found[1], found[2], _read(found[3]), bool(found[4]))


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _store(value: datetime) -> str:
    return _aware(value).astimezone(UTC).replace(tzinfo=None).isoformat(sep=" ")


def _read(value: datetime | str) -> datetime:
    if isinstance(value, str):
        return _aware(datetime.fromisoformat(value))
    return _aware(value)

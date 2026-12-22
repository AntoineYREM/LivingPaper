"""The sign-in locks, shared by the admin and the teachers: 5 failures for one key, then a wait."""

from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.domain.accounts import LOCK_AFTER, LOCK_MINUTES
from livingpaper.persistence.sql_dates import aware, read_date, store_date


class SqlSignInLocks:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def is_locked(self, kind: str, key: str, now: datetime) -> bool:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT locked_until FROM sign_in_lock WHERE kind = :kind AND lock_key = :lock_key"),
                {"kind": kind, "lock_key": key},
            ).first()
        if row is None or row[0] is None:
            return False
        return read_date(row[0]) > aware(now)

    def record_failure(self, kind: str, key: str, now: datetime) -> None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT failures, locked_until FROM sign_in_lock WHERE kind = :kind AND lock_key = :lock_key"),
                {"kind": kind, "lock_key": key},
            ).first()
            failures = 1 if row is None else int(row[0]) + 1
            if row is not None and row[1] is not None and read_date(row[1]) <= aware(now):
                failures = 1
            locked_until = store_date(aware(now) + timedelta(minutes=LOCK_MINUTES)) if failures >= LOCK_AFTER else None
            values = {
                "kind": kind,
                "lock_key": key,
                "failures": failures,
                "locked_until": locked_until,
                "updated_at": store_date(now),
            }
            if row is None:
                session.execute(
                    text(
                        "INSERT INTO sign_in_lock (kind, lock_key, failures, locked_until, updated_at) "
                        "VALUES (:kind, :lock_key, :failures, :locked_until, :updated_at)"
                    ),
                    values,
                )
            else:
                session.execute(
                    text(
                        "UPDATE sign_in_lock SET failures = :failures, locked_until = :locked_until, updated_at = :updated_at "
                        "WHERE kind = :kind AND lock_key = :lock_key"
                    ),
                    values,
                )
            session.commit()

    def clear_failures(self, kind: str, key: str) -> None:
        with self._sessions() as session:
            session.execute(
                text("DELETE FROM sign_in_lock WHERE kind = :kind AND lock_key = :lock_key"),
                {"kind": kind, "lock_key": key},
            )
            session.commit()

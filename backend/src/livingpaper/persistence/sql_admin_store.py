"""The admin account, sessions and sign-in locks in the database, through SQLAlchemy."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.accounts import AdminAccount, AdminSession, SecretBox
from livingpaper.domain.accounts import LOCK_AFTER, LOCK_MINUTES


class SqlAdminStore:
    def __init__(self, sessions: sessionmaker[Session], secrets: SecretBox) -> None:
        self._sessions = sessions
        self._secrets = secrets

    def get(self) -> AdminAccount | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT email, password_hash, totp_secret, last_totp_step FROM admin_account WHERE id = 1")
            ).first()
            if row is None:
                return None
            hashes = tuple(
                item[0]
                for item in session.execute(text("SELECT code_hash FROM admin_recovery_code WHERE used = :used"), {"used": False})
            )
        secret = self._secrets.unprotect(row[2])
        if secret is None:
            return None
        return AdminAccount(row[0], row[1], secret, row[3], hashes)

    def save_new(self, account: AdminAccount) -> None:
        protected = self._secrets.protect(account.totp_secret)
        with self._sessions() as session:
            session.execute(
                text(
                    "INSERT INTO admin_account (id, email, password_hash, totp_secret, last_totp_step) "
                    "VALUES (1, :email, :password_hash, :totp_secret, :last_totp_step)"
                ),
                {
                    "email": account.email,
                    "password_hash": account.password_hash,
                    "totp_secret": protected,
                    "last_totp_step": account.last_totp_step,
                },
            )
            for hashed in account.recovery_hashes:
                session.execute(
                    text("INSERT INTO admin_recovery_code (code_hash, used) VALUES (:code_hash, :used)"),
                    {"code_hash": hashed, "used": False},
                )
            session.commit()

    def replace_password(self, password_hash: str) -> None:
        with self._sessions() as session:
            session.execute(
                text("UPDATE admin_account SET password_hash = :password_hash WHERE id = 1"),
                {"password_hash": password_hash},
            )
            session.commit()

    def set_last_totp_step(self, step: int) -> None:
        with self._sessions() as session:
            session.execute(text("UPDATE admin_account SET last_totp_step = :step WHERE id = 1"), {"step": step})
            session.commit()

    def consume_recovery(self, code_hash: str) -> bool:
        with self._sessions() as session:
            unused = session.execute(
                text("SELECT id FROM admin_recovery_code WHERE code_hash = :code_hash AND used = :open"),
                {"code_hash": code_hash, "open": False},
            ).first()
            if unused is None:
                return False
            session.execute(
                text("UPDATE admin_recovery_code SET used = :used WHERE id = :id AND used = :open"),
                {"used": True, "id": unused[0], "open": False},
            )
            session.commit()
            still_unused = session.execute(
                text("SELECT id FROM admin_recovery_code WHERE id = :id AND used = :open"),
                {"id": unused[0], "open": False},
            ).first()
            return still_unused is None

    def recovery_hashes(self) -> tuple[str, ...]:
        with self._sessions() as session:
            return tuple(row[0] for row in session.execute(text("SELECT code_hash FROM admin_recovery_code")))

    def create_session(self, id_hash: str, expires_at: datetime) -> None:
        with self._sessions() as session:
            session.execute(
                text("INSERT INTO admin_session (id_hash, expires_at) VALUES (:id_hash, :expires_at)"),
                {"id_hash": id_hash, "expires_at": _store(expires_at)},
            )
            session.commit()

    def get_session(self, id_hash: str) -> AdminSession | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT id_hash, expires_at FROM admin_session WHERE id_hash = :id_hash"), {"id_hash": id_hash}
            ).first()
        if row is None:
            return None
        return AdminSession(row[0], _read(row[1]))

    def delete_session(self, id_hash: str) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM admin_session WHERE id_hash = :id_hash"), {"id_hash": id_hash})
            session.commit()

    def delete_all_sessions(self) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM admin_session"))
            session.commit()

    def session_hashes(self) -> tuple[str, ...]:
        with self._sessions() as session:
            return tuple(row[0] for row in session.execute(text("SELECT id_hash FROM admin_session")))

    def is_locked(self, kind: str, key: str, now: datetime) -> bool:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT locked_until FROM sign_in_lock WHERE kind = :kind AND lock_key = :lock_key"),
                {"kind": kind, "lock_key": key},
            ).first()
        if row is None or row[0] is None:
            return False
        return _read(row[0]) > _aware(now)

    def record_failure(self, kind: str, key: str, now: datetime) -> None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT failures, locked_until FROM sign_in_lock WHERE kind = :kind AND lock_key = :lock_key"),
                {"kind": kind, "lock_key": key},
            ).first()
            failures = 1 if row is None else int(row[0]) + 1
            locked_until = None
            if row is not None and row[1] is not None and _read(row[1]) <= _aware(now):
                failures = 1
            if failures >= LOCK_AFTER:
                locked_until = _store(_aware(now) + timedelta(minutes=LOCK_MINUTES))
            if row is None:
                session.execute(
                    text(
                        "INSERT INTO sign_in_lock (kind, lock_key, failures, locked_until) "
                        "VALUES (:kind, :lock_key, :failures, :locked_until)"
                    ),
                    {"kind": kind, "lock_key": key, "failures": failures, "locked_until": locked_until},
                )
            else:
                session.execute(
                    text(
                        "UPDATE sign_in_lock SET failures = :failures, locked_until = :locked_until "
                        "WHERE kind = :kind AND lock_key = :lock_key"
                    ),
                    {"kind": kind, "lock_key": key, "failures": failures, "locked_until": locked_until},
                )
            session.commit()

    def clear_failures(self, kind: str, key: str) -> None:
        with self._sessions() as session:
            session.execute(
                text("DELETE FROM sign_in_lock WHERE kind = :kind AND lock_key = :lock_key"),
                {"kind": kind, "lock_key": key},
            )
            session.commit()


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _store(value: datetime) -> str:
    # ISO text: Python 3.12 refuses the sqlite3 datetime adapter, and SQL Server reads the same text.
    return _aware(value).astimezone(UTC).replace(tzinfo=None).isoformat(sep=" ")


def _read(value: datetime | str) -> datetime:
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
        return _aware(parsed)
    return _aware(value)

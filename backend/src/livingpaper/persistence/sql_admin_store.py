"""The admin account, sessions and sign-in locks in the database, through SQLAlchemy."""

from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.accounts import AdminAccount, AdminSession, SecretBox
from livingpaper.persistence.sql_dates import read_date, store_date
from livingpaper.persistence.sql_sign_in_locks import SqlSignInLocks


class SqlAdminStore(SqlSignInLocks):
    def __init__(self, sessions: sessionmaker[Session], secrets: SecretBox) -> None:
        super().__init__(sessions)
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
                {"id_hash": id_hash, "expires_at": store_date(expires_at)},
            )
            session.commit()

    def get_session(self, id_hash: str) -> AdminSession | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT id_hash, expires_at FROM admin_session WHERE id_hash = :id_hash"), {"id_hash": id_hash}
            ).first()
        if row is None:
            return None
        return AdminSession(row[0], read_date(row[1]))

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

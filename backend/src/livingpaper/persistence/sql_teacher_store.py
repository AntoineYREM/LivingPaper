"""Teacher requests, accounts, sessions and rate locks in the database, through SQLAlchemy."""

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.teachers import TeacherAccount, TeacherRequest, TeacherSession
from livingpaper.domain.accounts import normalize_email
from livingpaper.persistence.sql_dates import read_date, store_date
from livingpaper.persistence.sql_sign_in_locks import SqlSignInLocks


class SqlTeacherStore(SqlSignInLocks):
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        super().__init__(sessions)

    def add_request(self, request: TeacherRequest) -> None:
        with self._sessions() as session:
            session.execute(
                text(
                    "INSERT INTO teacher_request (id, name, email, school, language, created_at) "
                    "VALUES (:id, :name, :email, :school, :language, :created_at)"
                ),
                {
                    "id": request.id,
                    "name": request.name,
                    "email": request.email,
                    "school": request.school,
                    "language": request.language,
                    "created_at": store_date(request.created_at),
                },
            )
            session.commit()

    def list_requests(self) -> tuple[TeacherRequest, ...]:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT id, name, email, school, language, created_at FROM teacher_request ORDER BY created_at DESC, id DESC"
                )
            )
            return tuple(_request(row) for row in rows)

    def get_request(self, request_id: str) -> TeacherRequest | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT id, name, email, school, language, created_at FROM teacher_request WHERE id = :id"),
                {"id": request_id},
            ).first()
        return None if row is None else _request(row)

    def request_by_email(self, email: str) -> TeacherRequest | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT id, name, email, school, language, created_at FROM teacher_request WHERE email = :email"),
                {"email": normalize_email(email)},
            ).first()
        return None if row is None else _request(row)

    def delete_request(self, request_id: str) -> bool:
        with self._sessions() as session:
            deleted = session.execute(text("DELETE FROM teacher_request WHERE id = :id"), {"id": request_id})
            session.commit()
            return bool(deleted.rowcount)  # type: ignore[attr-defined]

    def add_account(self, account: TeacherAccount) -> None:
        with self._sessions() as session:
            session.execute(
                text(
                    "INSERT INTO teacher_account (id, name, email, school, password_hash, language, disabled, created_at) "
                    "VALUES (:id, :name, :email, :school, :password_hash, :language, :disabled, :created_at)"
                ),
                _account_values(account),
            )
            session.commit()

    def list_accounts(self) -> tuple[TeacherAccount, ...]:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT id, name, email, school, password_hash, language, disabled, created_at "
                    "FROM teacher_account ORDER BY created_at DESC, id DESC"
                )
            )
            return tuple(_account(row) for row in rows)

    def get_account(self, teacher_id: str) -> TeacherAccount | None:
        with self._sessions() as session:
            row = session.execute(
                text(
                    "SELECT id, name, email, school, password_hash, language, disabled, created_at "
                    "FROM teacher_account WHERE id = :id"
                ),
                {"id": teacher_id},
            ).first()
        return None if row is None else _account(row)

    def account_by_email(self, email: str) -> TeacherAccount | None:
        with self._sessions() as session:
            row = session.execute(
                text(
                    "SELECT id, name, email, school, password_hash, language, disabled, created_at "
                    "FROM teacher_account WHERE email = :email"
                ),
                {"email": normalize_email(email)},
            ).first()
        return None if row is None else _account(row)

    def replace_account(self, account: TeacherAccount) -> None:
        with self._sessions() as session:
            session.execute(
                text(
                    "UPDATE teacher_account SET name = :name, email = :email, school = :school, "
                    "password_hash = :password_hash, language = :language, disabled = :disabled WHERE id = :id"
                ),
                _account_values(account),
            )
            session.commit()

    def delete_account(self, teacher_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM teacher_account WHERE id = :id"), {"id": teacher_id})
            session.commit()

    def create_session(self, teacher_session: TeacherSession) -> None:
        with self._sessions() as session:
            session.execute(
                text("INSERT INTO teacher_session (id_hash, teacher_id, expires_at) VALUES (:id_hash, :teacher_id, :expires_at)"),
                {
                    "id_hash": teacher_session.id_hash,
                    "teacher_id": teacher_session.teacher_id,
                    "expires_at": store_date(teacher_session.expires_at),
                },
            )
            session.commit()

    def get_session(self, id_hash: str) -> TeacherSession | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT id_hash, teacher_id, expires_at FROM teacher_session WHERE id_hash = :id_hash"),
                {"id_hash": id_hash},
            ).first()
        if row is None:
            return None
        return TeacherSession(str(row[0]), str(row[1]), read_date(row[2]))

    def delete_session(self, id_hash: str) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM teacher_session WHERE id_hash = :id_hash"), {"id_hash": id_hash})
            session.commit()

    def delete_sessions_of(self, teacher_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM teacher_session WHERE teacher_id = :teacher_id"), {"teacher_id": teacher_id})
            session.commit()


def _account_values(account: TeacherAccount) -> dict[str, object]:
    return {
        "id": account.id,
        "name": account.name,
        "email": account.email,
        "school": account.school,
        "password_hash": account.password_hash,
        "language": account.language,
        "disabled": account.disabled,
        "created_at": store_date(account.created_at),
    }


def _request(row: object) -> TeacherRequest:
    item: tuple[object, ...] = tuple(row)  # type: ignore[arg-type]
    created = item[5]
    return TeacherRequest(
        str(item[0]),
        str(item[1]),
        str(item[2]),
        str(item[3]),
        str(item[4]),
        read_date(created),
    )


def _account(row: object) -> TeacherAccount:
    item: tuple[object, ...] = tuple(row)  # type: ignore[arg-type]
    created = item[7]
    return TeacherAccount(
        str(item[0]),
        str(item[1]),
        str(item[2]),
        str(item[3]),
        str(item[4]),
        str(item[5]),
        bool(item[6]),
        read_date(created),
    )

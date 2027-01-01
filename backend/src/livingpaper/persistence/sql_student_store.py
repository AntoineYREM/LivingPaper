"""Students of a class, their sessions and the entry locks, in the database."""

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.students import AttemptLock, Student, StudentSession
from livingpaper.persistence.sql_dates import read_date, store_date


class SqlStudentStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def try_add(self, student: Student, max_students: int) -> bool:
        with self._sessions() as session:
            session.execute(text("UPDATE classroom SET name = name WHERE id = :id"), {"id": student.class_id})
            count = session.execute(
                text("SELECT COUNT(*) FROM student WHERE class_id = :class_id"),
                {"class_id": student.class_id},
            ).scalar_one()
            if int(count) >= max_students:
                session.commit()
                return False
            try:
                session.execute(
                    text(
                        "INSERT INTO student (id, class_id, name, name_key, code, created_at, last_message_at) "
                        "VALUES (:id, :class_id, :name, :name_key, :code, :created_at, :last_message_at)"
                    ),
                    _student_values(student),
                )
                session.commit()
            except IntegrityError:
                session.rollback()
                return False
            return True

    def get(self, student_id: str) -> Student | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT id, class_id, name, name_key, code, created_at, last_message_at FROM student WHERE id = :id"),
                {"id": student_id},
            ).first()
        return None if row is None else _student(row)

    def by_name(self, class_id: str, name_key: str) -> Student | None:
        with self._sessions() as session:
            row = session.execute(
                text(
                    "SELECT id, class_id, name, name_key, code, created_at, last_message_at FROM student "
                    "WHERE class_id = :class_id AND name_key = :name_key"
                ),
                {"class_id": class_id, "name_key": name_key},
            ).first()
        return None if row is None else _student(row)

    def of_class(self, class_id: str) -> tuple[Student, ...]:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT id, class_id, name, name_key, code, created_at, last_message_at FROM student "
                    "WHERE class_id = :class_id ORDER BY name_key, id"
                ),
                {"class_id": class_id},
            )
            return tuple(_student(row) for row in rows)

    def replace(self, student: Student) -> None:
        with self._sessions() as session:
            try:
                session.execute(
                    text(
                        "UPDATE student SET name = :name, name_key = :name_key, code = :code, "
                        "last_message_at = :last_message_at WHERE id = :id"
                    ),
                    _student_values(student),
                )
                session.commit()
            except IntegrityError:
                session.rollback()

    def note_message(self, student_id: str, at: datetime) -> None:
        with self._sessions() as session:
            session.execute(
                text("UPDATE student SET last_message_at = :at WHERE id = :id"), {"at": store_date(at), "id": student_id}
            )
            session.commit()

    def delete(self, student_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM student_session WHERE student_id = :id"), {"id": student_id})
            session.execute(text("DELETE FROM student WHERE id = :id"), {"id": student_id})
            session.commit()

    def silent_since(self, cutoff: datetime) -> tuple[Student, ...]:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT id, class_id, name, name_key, code, created_at, last_message_at FROM student "
                    "WHERE COALESCE(last_message_at, created_at) <= :cutoff"
                ),
                {"cutoff": store_date(cutoff)},
            )
            return tuple(_student(row) for row in rows)

    def save_session(self, session_row: StudentSession) -> None:
        with self._sessions() as session:
            session.execute(
                text("INSERT INTO student_session (id_hash, student_id, created_at) VALUES (:id_hash, :student_id, :created_at)"),
                {
                    "id_hash": session_row.id_hash,
                    "student_id": session_row.student_id,
                    "created_at": store_date(session_row.created_at),
                },
            )
            session.commit()

    def session(self, id_hash: str) -> StudentSession | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT id_hash, student_id, created_at FROM student_session WHERE id_hash = :id"),
                {"id": id_hash},
            ).first()
        if row is None:
            return None
        item: tuple[object, ...] = tuple(row)
        return StudentSession(str(item[0]), str(item[1]), read_date(item[2]))

    def delete_session(self, id_hash: str) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM student_session WHERE id_hash = :id"), {"id": id_hash})
            session.commit()

    def delete_sessions_of(self, student_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM student_session WHERE student_id = :id"), {"id": student_id})
            session.commit()

    def delete_sessions_of_class(self, class_id: str) -> None:
        with self._sessions() as session:
            session.execute(
                text("DELETE FROM student_session WHERE student_id IN (SELECT id FROM student WHERE class_id = :class_id)"),
                {"class_id": class_id},
            )
            session.commit()

    def lock(self, kind: str, lock_key: str) -> AttemptLock | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT kind, lock_key, failures, locked_until FROM student_lock WHERE kind = :kind AND lock_key = :key"),
                {"kind": kind, "key": lock_key},
            ).first()
        if row is None:
            return None
        item: tuple[object, ...] = tuple(row)
        until = None if item[3] is None else read_date(item[3])
        return AttemptLock(str(item[0]), str(item[1]), int(str(item[2])), until)

    def save_lock(self, lock: AttemptLock) -> None:
        with self._sessions() as session:
            exists = session.execute(
                text("SELECT kind FROM student_lock WHERE kind = :kind AND lock_key = :key"),
                {"kind": lock.kind, "key": lock.lock_key},
            ).first()
            values = {
                "kind": lock.kind,
                "key": lock.lock_key,
                "failures": lock.failures,
                "locked_until": None if lock.locked_until is None else store_date(lock.locked_until),
                "updated_at": store_date(datetime.now(UTC)),
            }
            if exists is None:
                session.execute(
                    text(
                        "INSERT INTO student_lock (kind, lock_key, failures, locked_until, updated_at) "
                        "VALUES (:kind, :key, :failures, :locked_until, :updated_at)"
                    ),
                    values,
                )
            else:
                session.execute(
                    text(
                        "UPDATE student_lock SET failures = :failures, locked_until = :locked_until, updated_at = :updated_at "
                        "WHERE kind = :kind AND lock_key = :key"
                    ),
                    values,
                )
            session.commit()

    def clear_lock(self, kind: str, lock_key: str) -> None:
        with self._sessions() as session:
            session.execute(
                text("DELETE FROM student_lock WHERE kind = :kind AND lock_key = :key"),
                {"kind": kind, "key": lock_key},
            )
            session.commit()


def _student(row: object) -> Student:
    item: tuple[object, ...] = tuple(row)  # type: ignore[arg-type]
    last = item[6]
    return Student(
        id=str(item[0]),
        class_id=str(item[1]),
        name=str(item[2]),
        name_key=str(item[3]),
        code=str(item[4]),
        created_at=read_date(item[5]),
        last_message_at=None if last is None else read_date(last),
    )


def _student_values(student: Student) -> dict[str, object]:
    return {
        "id": student.id,
        "class_id": student.class_id,
        "name": student.name,
        "name_key": student.name_key,
        "code": student.code,
        "created_at": store_date(student.created_at),
        "last_message_at": None if student.last_message_at is None else store_date(student.last_message_at),
    }

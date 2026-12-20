"""Classes of teachers and their books, in the database."""

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.classes import Classroom


class SqlClassStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def try_add(self, classroom: Classroom, max_classes: int) -> bool:
        with self._sessions() as session:
            # A write on the teacher row serializes two posts of the same teacher (SQLite and SQL Server).
            session.execute(
                text("UPDATE teacher_account SET name = name WHERE id = :id"),
                {"id": classroom.teacher_id},
            )
            count = session.execute(
                text("SELECT COUNT(*) FROM classroom WHERE teacher_id = :teacher_id"),
                {"teacher_id": classroom.teacher_id},
            ).scalar_one()
            if int(count) >= max_classes:
                session.commit()
                return False
            taken = session.execute(text("SELECT id FROM classroom WHERE code = :code"), {"code": classroom.code}).first()
            if taken is not None:
                session.commit()
                return False
            session.execute(
                text(
                    "INSERT INTO classroom (id, teacher_id, name, code, closed, budget, informed_at, created_at) "
                    "VALUES (:id, :teacher_id, :name, :code, :closed, :budget, :informed_at, :created_at)"
                ),
                _values(classroom),
            )
            _write_books(session, classroom)
            session.commit()
            return True

    def get(self, class_id: str) -> Classroom | None:
        with self._sessions() as session:
            row = session.execute(
                text("SELECT id, teacher_id, name, code, closed, budget, informed_at, created_at FROM classroom WHERE id = :id"),
                {"id": class_id},
            ).first()
            if row is None:
                return None
            return _classroom(row, _books(session, class_id))

    def by_code(self, code: str) -> Classroom | None:
        with self._sessions() as session:
            row = session.execute(
                text(
                    "SELECT id, teacher_id, name, code, closed, budget, informed_at, created_at FROM classroom WHERE code = :code"
                ),
                {"code": code},
            ).first()
            if row is None:
                return None
            return _classroom(row, _books(session, str(row[0])))

    def of_teacher(self, teacher_id: str) -> tuple[Classroom, ...]:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT id, teacher_id, name, code, closed, budget, informed_at, created_at FROM classroom "
                    "WHERE teacher_id = :teacher_id ORDER BY created_at, id"
                ),
                {"teacher_id": teacher_id},
            )
            return tuple(_classroom(row, _books(session, str(row[0]))) for row in rows)

    def list_all(self) -> tuple[Classroom, ...]:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT id, teacher_id, name, code, closed, budget, informed_at, created_at FROM classroom "
                    "ORDER BY created_at, id"
                )
            )
            return tuple(_classroom(row, _books(session, str(row[0]))) for row in rows)

    def replace(self, classroom: Classroom) -> None:
        with self._sessions() as session:
            session.execute(
                text("UPDATE classroom SET name = :name, code = :code, closed = :closed, budget = :budget WHERE id = :id"),
                {
                    "id": classroom.id,
                    "name": classroom.name,
                    "code": classroom.code,
                    "closed": classroom.closed,
                    "budget": str(classroom.budget),
                },
            )
            session.execute(text("DELETE FROM classroom_book WHERE classroom_id = :id"), {"id": classroom.id})
            _write_books(session, classroom)
            session.commit()

    def code_taken(self, code: str) -> bool:
        with self._sessions() as session:
            row = session.execute(text("SELECT id FROM classroom WHERE code = :code"), {"code": code}).first()
        return row is not None


def _write_books(session: Session, classroom: Classroom) -> None:
    for book_id in classroom.book_ids:
        session.execute(
            text("INSERT INTO classroom_book (classroom_id, book_id) VALUES (:classroom_id, :book_id)"),
            {"classroom_id": classroom.id, "book_id": book_id},
        )


def _books(session: Session, class_id: str) -> tuple[str, ...]:
    rows = session.execute(
        text("SELECT book_id FROM classroom_book WHERE classroom_id = :id ORDER BY book_id"),
        {"id": class_id},
    )
    return tuple(str(row[0]) for row in rows)


def _classroom(row: object, books: tuple[str, ...]) -> Classroom:
    values: tuple[object, ...] = tuple(row)  # type: ignore[arg-type]
    return Classroom(
        id=str(values[0]),
        teacher_id=str(values[1]),
        name=str(values[2]),
        code=str(values[3]),
        closed=bool(values[4]),
        budget=Decimal(str(values[5])),
        informed_at=_read(values[6]),
        created_at=_read(values[7]),
        book_ids=books,
    )


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _store(value: datetime) -> str:
    return _aware(value).astimezone(UTC).replace(tzinfo=None).isoformat(sep=" ")


def _read(value: object) -> datetime:
    if isinstance(value, str):
        return _aware(datetime.fromisoformat(value))
    if isinstance(value, datetime):
        return _aware(value)
    raise TypeError("A stored date is a datetime or its text.")


def _values(classroom: Classroom) -> dict[str, object]:
    return {
        "id": classroom.id,
        "teacher_id": classroom.teacher_id,
        "name": classroom.name,
        "code": classroom.code,
        "closed": classroom.closed,
        "budget": str(classroom.budget),
        "informed_at": _store(classroom.informed_at),
        "created_at": _store(classroom.created_at),
    }

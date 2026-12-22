"""Kill switch alerts of platform mode, in the database. The message is stored; it is never logged."""

import json

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.alerts import Alert
from livingpaper.persistence.sql_dates import read_date, store_date


class SqlAlertStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def save(self, alert: Alert) -> None:
        with self._sessions() as session:
            session.execute(
                text(
                    "INSERT INTO kill_switch_alert (id, conversation_id, message, categories, created_at, class_id) "
                    "VALUES (:id, :conversation_id, :message, :categories, :created_at, :class_id)"
                ),
                {
                    "id": alert.id,
                    "conversation_id": alert.conversation_id,
                    "message": alert.message,
                    "categories": json.dumps(list(alert.categories)),
                    "created_at": store_date(alert.created_at),
                    "class_id": alert.class_id,
                },
            )
            session.commit()

    def list_newest(self) -> tuple[Alert, ...]:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT id, conversation_id, message, categories, created_at, class_id, admin_handled_at, teacher_handled_at "
                    "FROM kill_switch_alert ORDER BY created_at DESC, id DESC"
                )
            )
            return tuple(_alert(row) for row in rows)

    def get(self, alert_id: str) -> Alert | None:
        with self._sessions() as session:
            row = session.execute(
                text(
                    "SELECT id, conversation_id, message, categories, created_at, class_id, admin_handled_at, teacher_handled_at "
                    "FROM kill_switch_alert WHERE id = :id"
                ),
                {"id": alert_id},
            ).first()
        return None if row is None else _alert(row)

    def mark_handled(self, alert: Alert) -> None:
        with self._sessions() as session:
            session.execute(
                text(
                    "UPDATE kill_switch_alert SET admin_handled_at = COALESCE(admin_handled_at, :admin), "
                    "teacher_handled_at = COALESCE(teacher_handled_at, :teacher) WHERE id = :id"
                ),
                {
                    "id": alert.id,
                    "admin": None if alert.admin_handled_at is None else store_date(alert.admin_handled_at),
                    "teacher": None if alert.teacher_handled_at is None else store_date(alert.teacher_handled_at),
                },
            )
            session.commit()

    def delete_for(self, conversation_id: str) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM kill_switch_alert WHERE conversation_id = :id"), {"id": conversation_id})
            session.commit()


def _alert(row: object) -> Alert:
    item: tuple[object, ...] = tuple(row)  # type: ignore[arg-type]
    raw = item[3]
    try:
        parsed = json.loads(str(raw))
    except ValueError:
        parsed = []
    categories = tuple(str(name) for name in parsed) if isinstance(parsed, list) else ()
    created = item[4]
    return Alert(
        id=str(item[0]),
        conversation_id=str(item[1]),
        message=str(item[2]),
        categories=categories,
        created_at=read_date(created),
        class_id=None if item[5] is None else str(item[5]),
        admin_handled_at=None if item[6] is None else read_date(item[6]),
        teacher_handled_at=None if item[7] is None else read_date(item[7]),
    )

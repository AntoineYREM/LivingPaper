"""Kill switch alerts of platform mode, in the database. The message is stored; it is never logged."""

import json
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.alerts import Alert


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
                    "created_at": _store(alert.created_at),
                    "class_id": alert.class_id,
                },
            )
            session.commit()

    def list_newest(self) -> tuple[Alert, ...]:
        with self._sessions() as session:
            rows = session.execute(
                text(
                    "SELECT id, conversation_id, message, categories, created_at, class_id FROM kill_switch_alert "
                    "ORDER BY created_at DESC, id DESC"
                )
            )
            return tuple(_alert(row) for row in rows)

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
        created_at=_read(created if isinstance(created, datetime | str) else str(created)),
        class_id=None if len(item) < 6 or item[5] is None else str(item[5]),
    )


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _store(value: datetime) -> str:
    return _aware(value).astimezone(UTC).replace(tzinfo=None).isoformat(sep=" ")


def _read(value: datetime | str) -> datetime:
    if isinstance(value, str):
        return _aware(datetime.fromisoformat(value))
    return _aware(value)

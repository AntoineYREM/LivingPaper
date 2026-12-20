"""The stored conversations of platform mode, in the database. Costs are not on these rows."""

from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.conversations import StoredConversation, StoredMessage


class SqlConversationStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def get(self, conversation_id: str) -> StoredConversation | None:
        with self._sessions() as session:
            row = session.execute(
                text(
                    "SELECT id, visitor_id, book_id, character_position, character_name, book_title, created_at, updated_at, blocked, "
                    "student_id, class_id, summary, summary_at, summary_message_count FROM conversation WHERE id = :id"
                ),
                {"id": conversation_id},
            ).first()
            if row is None:
                return None
            messages = tuple(
                StoredMessage(str(item[0]), str(item[1]), _read(item[2] if isinstance(item[2], datetime | str) else str(item[2])))
                for item in session.execute(
                    text(
                        "SELECT role, content, created_at FROM conversation_message WHERE conversation_id = :id ORDER BY position"
                    ),
                    {"id": conversation_id},
                )
            )
        return _conversation(row, messages)

    def list_newest(self) -> tuple[StoredConversation, ...]:
        with self._sessions() as session:
            rows = list(
                session.execute(
                    text(
                        "SELECT id, visitor_id, book_id, character_position, character_name, book_title, created_at, updated_at, blocked, "
                        "student_id, class_id, summary, summary_at, summary_message_count FROM conversation "
                        "ORDER BY updated_at DESC, id DESC"
                    )
                )
            )
            listed = []
            for row in rows:
                messages = tuple(
                    StoredMessage(
                        str(item[0]), str(item[1]), _read(item[2] if isinstance(item[2], datetime | str) else str(item[2]))
                    )
                    for item in session.execute(
                        text(
                            "SELECT role, content, created_at FROM conversation_message "
                            "WHERE conversation_id = :id ORDER BY position"
                        ),
                        {"id": row[0]},
                    )
                )
                listed.append(_conversation(row, messages))
        return tuple(listed)

    def save(self, conversation: StoredConversation) -> None:
        with self._sessions() as session:
            exists = session.execute(text("SELECT id FROM conversation WHERE id = :id"), {"id": conversation.id}).first()
            values = {
                "id": conversation.id,
                "visitor_id": conversation.visitor_id,
                "book_id": conversation.book_id,
                "character_position": conversation.character_position,
                "character_name": conversation.character_name,
                "book_title": conversation.book_title,
                "created_at": _store(conversation.created_at),
                "updated_at": _store(conversation.updated_at),
                "blocked": conversation.blocked,
                "student_id": conversation.student_id,
                "class_id": conversation.class_id,
                "summary": conversation.summary,
                "summary_at": None if conversation.summary_at is None else _store(conversation.summary_at),
                "summary_message_count": conversation.summary_message_count,
            }
            if exists is None:
                session.execute(
                    text(
                        "INSERT INTO conversation (id, visitor_id, book_id, character_position, character_name, book_title, "
                        "created_at, updated_at, blocked, student_id, class_id, summary, summary_at, summary_message_count) "
                        "VALUES (:id, :visitor_id, :book_id, :character_position, :character_name, :book_title, :created_at, "
                        ":updated_at, :blocked, :student_id, :class_id, :summary, :summary_at, :summary_message_count)"
                    ),
                    values,
                )
            else:
                session.execute(
                    text(
                        "UPDATE conversation SET visitor_id = :visitor_id, book_id = :book_id, "
                        "character_position = :character_position, character_name = :character_name, "
                        "book_title = :book_title, created_at = :created_at, updated_at = :updated_at, blocked = :blocked, "
                        "student_id = :student_id, class_id = :class_id, summary = :summary, summary_at = :summary_at, "
                        "summary_message_count = :summary_message_count WHERE id = :id"
                    ),
                    values,
                )
                session.execute(text("DELETE FROM conversation_message WHERE conversation_id = :id"), {"id": conversation.id})
            for position, message in enumerate(conversation.messages):
                session.execute(
                    text(
                        "INSERT INTO conversation_message (conversation_id, position, role, content, created_at) "
                        "VALUES (:conversation_id, :position, :role, :content, :created_at)"
                    ),
                    {
                        "conversation_id": conversation.id,
                        "position": position,
                        "role": message.role,
                        "content": message.content,
                        "created_at": _store(message.created_at),
                    },
                )
            session.commit()

    def delete(self, conversation_id: str) -> bool:
        with self._sessions() as session:
            found = session.execute(text("SELECT id FROM conversation WHERE id = :id"), {"id": conversation_id}).first()
            if found is None:
                return False
            session.execute(text("DELETE FROM kill_switch_alert WHERE conversation_id = :id"), {"id": conversation_id})
            session.execute(text("DELETE FROM conversation_message WHERE conversation_id = :id"), {"id": conversation_id})
            session.execute(text("DELETE FROM conversation WHERE id = :id"), {"id": conversation_id})
            session.commit()
            return True


def _conversation(row: object, messages: tuple[StoredMessage, ...]) -> StoredConversation:
    item: tuple[object, ...] = tuple(row)  # type: ignore[arg-type]
    created, updated = item[6], item[7]
    return StoredConversation(
        id=str(item[0]),
        visitor_id=str(item[1]),
        book_id=str(item[2]),
        character_position=int(str(item[3])),
        character_name=str(item[4]),
        book_title=str(item[5]),
        created_at=_read(created if isinstance(created, datetime | str) else str(created)),
        updated_at=_read(updated if isinstance(updated, datetime | str) else str(updated)),
        messages=messages,
        blocked=bool(item[8]) if len(item) > 8 else False,
        student_id=None if len(item) < 10 or item[9] is None else str(item[9]),
        class_id=None if len(item) < 11 or item[10] is None else str(item[10]),
        summary=None if len(item) < 12 or item[11] is None else str(item[11]),
        summary_at=None
        if len(item) < 13 or item[12] is None
        else _read(item[12] if isinstance(item[12], datetime | str) else str(item[12])),
        summary_message_count=None if len(item) < 14 or item[13] is None else int(str(item[13])),
    )


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _store(value: datetime) -> str:
    return _aware(value).astimezone(UTC).replace(tzinfo=None).isoformat(sep=" ")


def _read(value: datetime | str) -> datetime:
    if isinstance(value, str):
        return _aware(datetime.fromisoformat(value))
    return _aware(value)

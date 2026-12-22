"""The stored conversations of platform mode, in the database. Costs are not on these rows."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnClause, column, select, table, text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.application.conversations import StoredConversation, StoredMessage
from livingpaper.persistence.sql_dates import read_date, store_date

# The columns _conversation reads, in its order.
_ROW: tuple[ColumnClause[Any], ...] = tuple(
    column(name)
    for name in (
        *("id", "visitor_id", "book_id", "character_position", "character_name", "book_title", "created_at", "updated_at"),
        *("blocked", "student_id", "class_id", "summary", "summary_at", "summary_message_count"),
    )
)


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
                StoredMessage(str(item[0]), str(item[1]), read_date(item[2]))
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
            messages = _by_conversation(
                session.execute(
                    text(
                        "SELECT conversation_id, role, content, created_at FROM conversation_message "
                        "ORDER BY conversation_id, position"
                    )
                )
            )
        return tuple(_conversation(row, tuple(messages.get(str(row[0]), ()))) for row in rows)

    def page(self, start: int, size: int) -> tuple[StoredConversation, ...]:
        # Written with SQLAlchemy: SQLite and SQL Server do not ask for a part of a list with the same words.
        newest = (
            select(*_ROW).select_from(table("conversation")).order_by(_ROW[7].desc(), _ROW[0].desc()).limit(size).offset(start)
        )
        with self._sessions() as session:
            return tuple(_conversation(row, ()) for row in session.execute(newest))

    def of_student(self, student_id: str) -> tuple[StoredConversation, ...]:
        with self._sessions() as session:
            rows = list(
                session.execute(
                    text(
                        "SELECT id, visitor_id, book_id, character_position, character_name, book_title, created_at, updated_at, blocked, "
                        "student_id, class_id, summary, summary_at, summary_message_count FROM conversation "
                        "WHERE student_id = :student_id ORDER BY updated_at DESC, id DESC"
                    ),
                    {"student_id": student_id},
                )
            )
            messages = _by_conversation(
                session.execute(
                    text(
                        "SELECT m.conversation_id, m.role, m.content, m.created_at FROM conversation_message m "
                        "JOIN conversation c ON c.id = m.conversation_id WHERE c.student_id = :student_id "
                        "ORDER BY m.conversation_id, m.position"
                    ),
                    {"student_id": student_id},
                )
            )
        return tuple(_conversation(row, tuple(messages.get(str(row[0]), ()))) for row in rows)

    def ids_of_class(self, class_id: str) -> tuple[str, ...]:
        with self._sessions() as session:
            rows = session.execute(text("SELECT id FROM conversation WHERE class_id = :class_id"), {"class_id": class_id})
            return tuple(str(row[0]) for row in rows)

    def student_ids_before(self, cutoff: datetime) -> tuple[str, ...]:
        with self._sessions() as session:
            rows = session.execute(
                text("SELECT id FROM conversation WHERE student_id IS NOT NULL AND updated_at <= :cutoff"),
                {"cutoff": store_date(cutoff)},
            )
            return tuple(str(row[0]) for row in rows)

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
                "created_at": store_date(conversation.created_at),
                "updated_at": store_date(conversation.updated_at),
                "blocked": conversation.blocked,
                "student_id": conversation.student_id,
                "class_id": conversation.class_id,
                "summary": conversation.summary,
                "summary_at": None if conversation.summary_at is None else store_date(conversation.summary_at),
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
                        "created_at": store_date(message.created_at),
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


def _by_conversation(rows: Iterable[Any]) -> dict[str, list[StoredMessage]]:
    """One query for the messages of a whole list, not one for each conversation."""
    found: dict[str, list[StoredMessage]] = {}
    for conversation_id, role, content, created_at in rows:
        found.setdefault(str(conversation_id), []).append(StoredMessage(str(role), str(content), read_date(created_at)))
    return found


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
        created_at=read_date(created),
        updated_at=read_date(updated),
        messages=messages,
        blocked=bool(item[8]) if len(item) > 8 else False,
        student_id=None if len(item) < 10 or item[9] is None else str(item[9]),
        class_id=None if len(item) < 11 or item[10] is None else str(item[10]),
        summary=None if len(item) < 12 or item[11] is None else str(item[11]),
        summary_at=None if len(item) < 13 or item[12] is None else read_date(item[12]),
        summary_message_count=None if len(item) < 14 or item[13] is None else int(str(item[13])),
    )

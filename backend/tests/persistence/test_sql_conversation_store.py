"""PAPER-146: public conversations in the database, with their messages, dates and visitor id. Deleting a conversation
removes its messages; nothing about costs lives on the conversation row."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Engine, inspect, text

from livingpaper.application.conversations import StoredConversation, StoredMessage
from livingpaper.persistence.database import current_revision, database_url, migrate, open_engine, open_sessions
from livingpaper.persistence.sql_conversation_store import SqlConversationStore

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
VISITOR = "a" * 43
OTHER = "b" * 43


def store_of(tmp_path: Path) -> tuple[SqlConversationStore, Engine]:
    engine = open_engine(database_url(None, tmp_path))
    migrate(engine)
    return SqlConversationStore(open_sessions(engine)), engine


def conversation(
    conversation_id: str = "c" * 32,
    visitor_id: str = VISITOR,
    updated: datetime = NOW,
    book_id: str = "alice",
    position: int = 1,
) -> StoredConversation:
    return StoredConversation(
        id=conversation_id,
        visitor_id=visitor_id,
        book_id=book_id,
        character_position=position,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        created_at=NOW,
        updated_at=updated,
        messages=(
            StoredMessage("user", "Hello", NOW),
            StoredMessage("assistant", "Good day.", NOW),
        ),
    )


def test_the_fourth_migration_adds_the_conversation_tables(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        tables = inspect(engine).get_table_names()
        columns = {column["name"] for column in inspect(engine).get_columns("conversation")}
        revision = current_revision(engine)
    finally:
        engine.dispose()

    assert revision == "0008"
    assert "conversation" in tables and "conversation_message" in tables
    assert "visitor_id" in columns and "book_id" in columns and "character_position" in columns
    assert "created_at" in columns and "updated_at" in columns
    assert "cost" not in columns and "price" not in columns and "tokens" not in columns


def test_a_conversation_is_saved_with_its_visitor_book_character_dates_and_messages(tmp_path: Path) -> None:
    store, engine = store_of(tmp_path)
    try:
        store.save(conversation())
        loaded = store.get("c" * 32)
    finally:
        engine.dispose()

    assert loaded is not None
    assert loaded.visitor_id == VISITOR
    assert loaded.book_id == "alice" and loaded.character_position == 1
    assert loaded.created_at == NOW and loaded.updated_at == NOW
    assert [message.content for message in loaded.messages] == ["Hello", "Good day."]
    assert [message.role for message in loaded.messages] == ["user", "assistant"]


def test_conversations_are_listed_newest_first(tmp_path: Path) -> None:
    store, engine = store_of(tmp_path)
    try:
        store.save(conversation("1" * 32, updated=NOW))
        store.save(conversation("2" * 32, updated=NOW + timedelta(hours=1), book_id="cyrano", position=2))
        listed = store.list_newest()
    finally:
        engine.dispose()

    assert [item.id for item in listed] == ["2" * 32, "1" * 32]
    assert listed[0].book_id == "cyrano" and listed[0].character_position == 2
    assert listed[0].updated_at == NOW + timedelta(hours=1)


def test_deleting_a_conversation_removes_its_messages_and_leaves_no_cost_row_behind(tmp_path: Path) -> None:
    store, engine = store_of(tmp_path)
    try:
        store.save(conversation())
        assert store.delete("c" * 32) is True
        assert store.get("c" * 32) is None
        with engine.connect() as connection:
            leftover = connection.execute(text("SELECT COUNT(*) FROM conversation_message")).scalar_one()
            tables = inspect(engine).get_table_names()
    finally:
        engine.dispose()

    assert leftover == 0
    assert "cost" not in tables and "message_cost" not in tables


def test_a_missing_conversation_is_not_deleted(tmp_path: Path) -> None:
    store, engine = store_of(tmp_path)
    try:
        assert store.delete("d" * 32) is False
    finally:
        engine.dispose()

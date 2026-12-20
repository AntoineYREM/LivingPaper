"""PAPER-148: kill switch alerts live with their conversation and leave when it is deleted."""

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, inspect, text

from livingpaper.application.alerts import Alert
from livingpaper.application.conversations import StoredConversation, StoredMessage
from livingpaper.persistence.database import current_revision, database_url, migrate, open_engine, open_sessions
from livingpaper.persistence.sql_alert_store import SqlAlertStore
from livingpaper.persistence.sql_conversation_store import SqlConversationStore

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
CONVERSATION = "c" * 32


def stores(tmp_path: Path) -> tuple[SqlConversationStore, SqlAlertStore, Engine]:
    engine = open_engine(database_url(None, tmp_path))
    migrate(engine)
    sessions = open_sessions(engine)
    return SqlConversationStore(sessions), SqlAlertStore(sessions), engine


def test_the_seventh_migration_adds_blocked_conversations_and_alerts(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        tables = inspect(engine).get_table_names()
        columns = {column["name"] for column in inspect(engine).get_columns("conversation")}
        revision = current_revision(engine)
    finally:
        engine.dispose()

    assert revision == "0010"
    assert "blocked" in columns
    assert "kill_switch_alert" in tables


def test_an_alert_is_saved_with_the_message_categories_conversation_and_date(tmp_path: Path) -> None:
    conversations, alerts, engine = stores(tmp_path)
    try:
        conversations.save(
            StoredConversation(
                id=CONVERSATION,
                visitor_id="a" * 43,
                book_id="alice",
                character_position=1,
                character_name="Alice",
                book_title="Alice's Adventures in Wonderland",
                created_at=NOW,
                updated_at=NOW,
                messages=(StoredMessage("user", "Help", NOW),),
                blocked=True,
            )
        )
        alerts.save(
            Alert(
                id="1",
                conversation_id=CONVERSATION,
                message="Help",
                categories=("self-harm",),
                created_at=NOW,
            )
        )
        listed = alerts.list_newest()
        loaded = conversations.get(CONVERSATION)
    finally:
        engine.dispose()

    assert loaded is not None and loaded.blocked is True
    assert len(listed) == 1
    assert listed[0].message == "Help"
    assert listed[0].categories == ("self-harm",)
    assert listed[0].conversation_id == CONVERSATION
    assert listed[0].created_at == NOW


def test_deleting_a_conversation_deletes_its_alerts(tmp_path: Path) -> None:
    conversations, alerts, engine = stores(tmp_path)
    try:
        conversations.save(
            StoredConversation(
                id=CONVERSATION,
                visitor_id="a" * 43,
                book_id="alice",
                character_position=1,
                character_name="Alice",
                book_title="Alice's Adventures in Wonderland",
                created_at=NOW,
                updated_at=NOW,
                messages=(StoredMessage("user", "Help", NOW),),
                blocked=True,
            )
        )
        alerts.save(Alert(id="1", conversation_id=CONVERSATION, message="Help", categories=("self-harm",), created_at=NOW))
        conversations.delete(CONVERSATION)
        leftover = alerts.list_newest()
        with engine.connect() as connection:
            count = connection.execute(text("SELECT COUNT(*) FROM kill_switch_alert")).scalar_one()
    finally:
        engine.dispose()

    assert leftover == ()
    assert count == 0

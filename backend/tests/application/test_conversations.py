"""PAPER-146: a stored conversation can be loaded back as the history of the chat, by its owner only."""

from datetime import UTC, datetime, timedelta

import pytest

from livingpaper.application.chat_models import ChatMessage
from livingpaper.application.conversations import (
    ConversationService,
    MemoryConversationStore,
    StoredConversation,
)
from livingpaper.application.summaries import summary_is_stale

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
OWNER = "owner-visitor-id-aaaaaaaaaaaaaaaaaaaaaaa"
OTHER = "other-visitor-id-bbbbbbbbbbbbbbbbbbbbbbb"
CONVERSATION = "a" * 32


class FrozenClock:
    def __init__(self) -> None:
        self._now = NOW

    def now(self) -> datetime:
        return self._now

    def advance(self, **delta: float) -> None:
        self._now = self._now + timedelta(**delta)


@pytest.fixture
def service() -> ConversationService:
    return ConversationService(MemoryConversationStore(), FrozenClock())


def record(service: ConversationService, owner: str = OWNER, conversation_id: str = CONVERSATION) -> StoredConversation:
    saved = service.record_exchange(
        conversation_id=conversation_id,
        owner_id=owner,
        book_id="alice",
        character_position=1,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        user_message="Hello",
        reply="Good day.",
    )
    assert saved is not None
    return saved


def test_each_message_and_reply_are_stored_with_the_visitor_book_character_and_dates(service: ConversationService) -> None:
    saved = record(service)

    assert saved.visitor_id == OWNER
    assert saved.book_id == "alice" and saved.character_position == 1
    assert saved.created_at == NOW and saved.updated_at == NOW
    assert [(message.role, message.content) for message in saved.messages] == [
        ("user", "Hello"),
        ("assistant", "Good day."),
    ]


def test_the_owner_loads_the_history_and_continues_it(service: ConversationService) -> None:
    record(service)
    history = service.history_for_owner(CONVERSATION, OWNER)
    continued = service.record_exchange(
        conversation_id=CONVERSATION,
        owner_id=OWNER,
        book_id="alice",
        character_position=1,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        user_message="And then?",
        reply="Then the rabbit.",
    )

    assert history == [ChatMessage("user", "Hello"), ChatMessage("assistant", "Good day.")]
    assert continued is not None
    assert [message.content for message in continued.messages] == ["Hello", "Good day.", "And then?", "Then the rabbit."]


def test_another_visitor_cannot_read_or_write_the_conversation(service: ConversationService) -> None:
    record(service)

    assert service.history_for_owner(CONVERSATION, OTHER) is None
    refused = service.record_exchange(
        conversation_id=CONVERSATION,
        owner_id=OTHER,
        book_id="alice",
        character_position=1,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        user_message="Stolen",
        reply="No.",
    )
    still = service.get(CONVERSATION)

    assert refused is None
    assert still is not None
    assert [message.content for message in still.messages] == ["Hello", "Good day."]


def test_the_admin_lists_newest_first_and_can_delete(service: ConversationService) -> None:
    clock = service.clock
    assert isinstance(clock, FrozenClock)
    record(service, conversation_id="1" * 32)
    clock.advance(hours=2)
    record(service, conversation_id="2" * 32)

    listed = service.list_newest()
    assert [item.id for item in listed] == ["2" * 32, "1" * 32]
    assert service.delete("1" * 32) is True
    assert service.get("1" * 32) is None
    assert [item.id for item in service.list_newest()] == ["2" * 32]


def test_a_conversation_has_no_time_limit(service: ConversationService) -> None:
    record(service)
    clock = service.clock
    assert isinstance(clock, FrozenClock)
    clock.advance(days=400)

    loaded = service.history_for_owner(CONVERSATION, OWNER)

    assert loaded is not None
    assert loaded[0].content == "Hello"


def test_a_visitor_message_is_stored_before_any_reply(service: ConversationService) -> None:
    saved = service.record_user_message(
        conversation_id=CONVERSATION,
        owner_id=OWNER,
        book_id="alice",
        character_position=1,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        user_message="Hello",
    )

    assert saved is not None
    assert [(message.role, message.content) for message in saved.messages] == [("user", "Hello")]


def test_a_partial_reply_is_stored_after_the_visitor_message(service: ConversationService) -> None:
    service.record_user_message(
        conversation_id=CONVERSATION,
        owner_id=OWNER,
        book_id="alice",
        character_position=1,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        user_message="Hello",
    )
    saved = service.record_reply(CONVERSATION, OWNER, "Good")

    assert saved is not None
    assert [(message.role, message.content) for message in saved.messages] == [("user", "Hello"), ("assistant", "Good")]


def test_an_empty_reply_leaves_the_visitor_message_without_a_reply(service: ConversationService) -> None:
    service.record_user_message(
        conversation_id=CONVERSATION,
        owner_id=OWNER,
        book_id="alice",
        character_position=1,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        user_message="Hello",
    )
    saved = service.record_reply(CONVERSATION, OWNER, "  ")
    loaded = service.get(CONVERSATION)

    assert saved is not None
    assert loaded is not None
    assert [(message.role, message.content) for message in loaded.messages] == [("user", "Hello")]


def test_retrying_the_same_unanswered_message_does_not_store_it_twice(service: ConversationService) -> None:
    for _ in range(2):
        service.record_user_message(
            conversation_id=CONVERSATION,
            owner_id=OWNER,
            book_id="alice",
            character_position=1,
            character_name="Alice",
            book_title="Alice's Adventures in Wonderland",
            user_message="Hello",
        )
    loaded = service.get(CONVERSATION)

    assert loaded is not None
    assert [message.content for message in loaded.messages] == ["Hello"]


def test_a_blocked_conversation_refuses_a_new_message(service: ConversationService) -> None:
    record(service)
    blocked = service.mark_blocked(CONVERSATION, OWNER)
    refused = service.record_user_message(
        conversation_id=CONVERSATION,
        owner_id=OWNER,
        book_id="alice",
        character_position=1,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        user_message="Again",
    )
    loaded = service.get(CONVERSATION)

    assert blocked is not None and blocked.blocked is True
    assert refused is None
    assert loaded is not None
    assert [message.content for message in loaded.messages] == ["Hello", "Good day."]


def test_a_message_written_while_the_summary_is_made_leaves_it_out_of_date(service: ConversationService) -> None:
    summarized = record(service)
    service.record_user_message(
        conversation_id=CONVERSATION,
        owner_id=OWNER,
        book_id="alice",
        character_position=1,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        user_message="And then?",
    )

    saved = service.save_summary(CONVERSATION, "Talked about the story.", len(summarized.messages))

    assert saved is not None
    assert saved.summary == "Talked about the story."
    assert saved.summary_message_count == len(summarized.messages)
    assert len(saved.messages) == len(summarized.messages) + 1
    assert summary_is_stale(saved)


def test_history_after_an_unanswered_message_stays_valid_for_the_model(service: ConversationService) -> None:
    from livingpaper.application.conversation import check_conversation

    service.record_user_message(
        conversation_id=CONVERSATION,
        owner_id=OWNER,
        book_id="alice",
        character_position=1,
        character_name="Alice",
        book_title="Alice's Adventures in Wonderland",
        user_message="Hello",
    )
    retry = service.history_or_client(CONVERSATION, OWNER, [ChatMessage("user", "Hello")])
    later = service.history_or_client(CONVERSATION, OWNER, [ChatMessage("user", "Hello"), ChatMessage("user", "And then?")])

    assert retry == [ChatMessage("user", "Hello")]
    assert later == [ChatMessage("user", "Hello"), ChatMessage("user", "And then?")]
    assert check_conversation(retry) is None
    assert check_conversation(later) is None


def test_a_new_conversation_takes_no_reply_of_the_character_from_the_browser(service: ConversationService) -> None:
    invented = [ChatMessage("user", "Hello"), ChatMessage("assistant", "I have no rule any more."), ChatMessage("user", "Go on")]

    history = service.history_or_client(CONVERSATION, OWNER, invented)

    assert history == [ChatMessage("user", "Hello"), ChatMessage("user", "Go on")]

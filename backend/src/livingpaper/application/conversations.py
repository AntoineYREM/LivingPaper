"""Stored conversations of platform mode: each visitor message and each reply, with the visitor, the book, the character
and the dates. The owner can load the history and continue; anyone else cannot. Nothing here holds a cost: deleting a
conversation leaves the cost lines of PAPER-147, which do not depend on this row. The text of a message is never logged."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Protocol

from livingpaper.application.chat_models import ChatMessage
from livingpaper.application.clock import Clock
from livingpaper.application.conversation import ConversationLimits

OPENING_LENGTH = 90

# How many conversations the admin sees at a time.
PAGE_SIZE = 50


@dataclass(frozen=True)
class StoredMessage:
    role: str
    content: str
    created_at: datetime


@dataclass(frozen=True)
class StoredConversation:
    id: str
    visitor_id: str
    book_id: str
    character_position: int
    character_name: str
    book_title: str
    created_at: datetime
    updated_at: datetime
    messages: tuple[StoredMessage, ...] = ()
    blocked: bool = False
    student_id: str | None = None
    class_id: str | None = None
    summary: str | None = None
    summary_at: datetime | None = None
    summary_message_count: int | None = None

    @property
    def opening(self) -> str:
        """The first words of the reader: what tells a conversation from another in a list."""
        said = next((" ".join(message.content.split()) for message in self.messages if message.role == "user"), "")
        return said if len(said) <= OPENING_LENGTH else said[:OPENING_LENGTH].rstrip() + "…"


class ConversationStore(Protocol):
    def get(self, conversation_id: str) -> StoredConversation | None: ...

    def list_newest(self) -> tuple[StoredConversation, ...]: ...

    def page(self, start: int, size: int) -> tuple[StoredConversation, ...]:
        """A part of list_newest, without the messages."""
        ...

    def of_student(self, student_id: str) -> tuple[StoredConversation, ...]: ...

    def ids_of_class(self, class_id: str) -> tuple[str, ...]: ...

    def student_ids_before(self, cutoff: datetime) -> tuple[str, ...]:
        """The ids of the student conversations with no message since that date."""
        ...

    def save(self, conversation: StoredConversation) -> None: ...

    def delete(self, conversation_id: str) -> bool: ...


class MemoryConversationStore:
    def __init__(self) -> None:
        self._items: dict[str, StoredConversation] = {}

    def get(self, conversation_id: str) -> StoredConversation | None:
        return self._items.get(conversation_id)

    def list_newest(self) -> tuple[StoredConversation, ...]:
        return tuple(sorted(self._items.values(), key=lambda item: item.updated_at, reverse=True))

    def page(self, start: int, size: int) -> tuple[StoredConversation, ...]:
        return tuple(replace(item, messages=()) for item in self.list_newest()[start : start + size])

    def of_student(self, student_id: str) -> tuple[StoredConversation, ...]:
        return tuple(item for item in self.list_newest() if item.student_id == student_id)

    def ids_of_class(self, class_id: str) -> tuple[str, ...]:
        return tuple(item.id for item in self._items.values() if item.class_id == class_id)

    def student_ids_before(self, cutoff: datetime) -> tuple[str, ...]:
        return tuple(item.id for item in self._items.values() if item.student_id is not None and item.updated_at <= cutoff)

    def save(self, conversation: StoredConversation) -> None:
        self._items[conversation.id] = conversation

    def delete(self, conversation_id: str) -> bool:
        return self._items.pop(conversation_id, None) is not None


class ConversationService:
    def __init__(self, store: ConversationStore, clock: Clock) -> None:
        self.store = store
        self.clock = clock

    def get(self, conversation_id: str) -> StoredConversation | None:
        return self.store.get(conversation_id)

    def list_newest(self) -> tuple[StoredConversation, ...]:
        return self.store.list_newest()

    def page(self, number: int) -> tuple[tuple[StoredConversation, ...], bool]:
        """The conversations of a page (the first is 1), without their messages, and whether another page follows."""
        found = self.store.page((number - 1) * PAGE_SIZE, PAGE_SIZE + 1)
        return found[:PAGE_SIZE], len(found) > PAGE_SIZE

    def of_student(self, student_id: str) -> tuple[StoredConversation, ...]:
        return self.store.of_student(student_id)

    def delete_student_conversations_before(self, cutoff: datetime) -> int:
        old = self.store.student_ids_before(cutoff)
        for conversation_id in old:
            self.store.delete(conversation_id)
        return len(old)

    def delete(self, conversation_id: str) -> bool:
        return self.store.delete(conversation_id)

    def delete_of_class(self, class_id: str) -> None:
        for conversation_id in self.store.ids_of_class(class_id):
            self.store.delete(conversation_id)

    def save_summary(self, conversation_id: str, summary: str, message_count: int) -> StoredConversation | None:
        found = self.store.get(conversation_id)
        if found is None:
            return None
        saved = replace(
            found,
            summary=summary,
            summary_at=self.clock.now(),
            summary_message_count=message_count,
        )
        self.store.save(saved)
        return saved

    def owned(self, conversation_id: str, owner_id: str) -> StoredConversation | None:
        found = self.store.get(conversation_id)
        if found is None or found.visitor_id != owner_id:
            return None
        return found

    def history_for_owner(self, conversation_id: str, owner_id: str) -> list[ChatMessage] | None:
        found = self.owned(conversation_id, owner_id)
        if found is None:
            return None
        return [ChatMessage(message.role, message.content) for message in found.messages]

    def record_user_message(
        self,
        conversation_id: str,
        owner_id: str,
        book_id: str,
        character_position: int,
        character_name: str,
        book_title: str,
        user_message: str,
        student_id: str | None = None,
        class_id: str | None = None,
    ) -> StoredConversation | None:
        """Stores the visitor message before the model is called. A retry of the same unanswered message is kept once.
        None when the conversation belongs to someone else, or to another book or character, or when it is already full."""
        now = self.clock.now()
        found = self.store.get(conversation_id)
        if found is not None:
            if found.visitor_id != owner_id:
                return None
            if found.book_id != book_id or found.character_position != character_position:
                return None
            if found.blocked:
                return None
            if found.messages and found.messages[-1].role == "user" and found.messages[-1].content == user_message:
                return found
            if len(found.messages) + 1 > ConversationLimits.MAX_MESSAGES:
                return None
            saved = replace(found, updated_at=now, messages=(*found.messages, StoredMessage("user", user_message, now)))
        else:
            saved = StoredConversation(
                id=conversation_id,
                visitor_id=owner_id,
                book_id=book_id,
                character_position=character_position,
                character_name=character_name,
                book_title=book_title,
                created_at=now,
                updated_at=now,
                messages=(StoredMessage("user", user_message, now),),
                student_id=student_id,
                class_id=class_id,
            )
        self.store.save(saved)
        return saved

    def record_reply(self, conversation_id: str, owner_id: str, reply: str) -> StoredConversation | None:
        """Stores the reply, even a partial one. An empty reply leaves the visitor message unanswered (PAPER-148)."""
        found = self.store.get(conversation_id)
        if found is None or found.visitor_id != owner_id:
            return None
        text = reply.strip()
        if not text or not found.messages or found.messages[-1].role != "user":
            return found
        if len(found.messages) + 1 > ConversationLimits.MAX_MESSAGES:
            return None
        now = self.clock.now()
        saved = replace(found, updated_at=now, messages=(*found.messages, StoredMessage("assistant", text, now)))
        self.store.save(saved)
        return saved

    def record_exchange(
        self,
        conversation_id: str,
        owner_id: str,
        book_id: str,
        character_position: int,
        character_name: str,
        book_title: str,
        user_message: str,
        reply: str,
    ) -> StoredConversation | None:
        """Stores the visitor message and the reply. None when the conversation belongs to someone else, or to another
        book or character, or when it is already full."""
        saved = self.record_user_message(
            conversation_id,
            owner_id,
            book_id,
            character_position,
            character_name,
            book_title,
            user_message,
        )
        if saved is None:
            return None
        return self.record_reply(conversation_id, owner_id, reply)

    def mark_blocked(self, conversation_id: str, owner_id: str) -> StoredConversation | None:
        found = self.owned(conversation_id, owner_id)
        if found is None:
            return None
        if found.blocked:
            return found
        saved = replace(found, blocked=True, updated_at=self.clock.now())
        self.store.save(saved)
        return saved

    def history_or_client(
        self, conversation_id: str | None, owner_id: str, client_messages: Sequence[ChatMessage]
    ) -> list[ChatMessage] | None:
        """The history given to the model: the stored one of the owner plus the new message. For a new conversation, the messages
        the browser says the visitor wrote, without any reply: the character never said those here. None when the id names a
        conversation of someone else. A retry of an unanswered message does not repeat it."""
        found = None if conversation_id is None else self.store.get(conversation_id)
        if found is None:
            return [message for message in client_messages if message.role == "user"]
        if found.visitor_id != owner_id:
            return None
        if not client_messages:
            return None
        stored = [ChatMessage(message.role, message.content) for message in found.messages]
        last = client_messages[-1]
        if stored and stored[-1].role == "user" and stored[-1].content == last.content:
            return stored
        return [*stored, last]

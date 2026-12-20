"""Kill switch alerts of platform mode: the message, the categories, the conversation and the date. The admin reads them.
The text of a message is never logged. An alert leaves with its conversation."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from livingpaper.application.clock import Clock


@dataclass(frozen=True)
class Alert:
    id: str
    conversation_id: str
    message: str
    categories: tuple[str, ...]
    created_at: datetime
    class_id: str | None = None


class AlertStore(Protocol):
    def save(self, alert: Alert) -> None: ...

    def list_newest(self) -> tuple[Alert, ...]: ...

    def delete_for(self, conversation_id: str) -> None: ...


class MemoryAlertStore:
    def __init__(self) -> None:
        self._items: dict[str, Alert] = {}

    def save(self, alert: Alert) -> None:
        self._items[alert.id] = alert

    def list_newest(self) -> tuple[Alert, ...]:
        return tuple(sorted(self._items.values(), key=lambda item: item.created_at, reverse=True))

    def delete_for(self, conversation_id: str) -> None:
        self._items = {key: item for key, item in self._items.items() if item.conversation_id != conversation_id}


class AlertService:
    def __init__(self, store: AlertStore, clock: Clock) -> None:
        self.store = store
        self.clock = clock

    def record(
        self,
        conversation_id: str,
        message: str,
        categories: tuple[str, ...],
        alert_id: str,
        class_id: str | None = None,
    ) -> Alert:
        alert = Alert(
            id=alert_id,
            conversation_id=conversation_id,
            message=message,
            categories=categories,
            created_at=self.clock.now(),
            class_id=class_id,
        )
        self.store.save(alert)
        return alert

    def list_newest(self) -> tuple[Alert, ...]:
        return self.store.list_newest()

    def delete_for(self, conversation_id: str) -> None:
        self.store.delete_for(conversation_id)

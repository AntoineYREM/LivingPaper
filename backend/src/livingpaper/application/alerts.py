"""Kill switch alerts of platform mode: the message, the categories, the conversation and the date. The admin reads them.
The text of a message is never logged. An alert leaves with its conversation."""

from dataclasses import dataclass, replace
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
    # Each reader marks it for themselves: the admin never hides an alert from the teacher, nor the teacher from the admin.
    admin_handled_at: datetime | None = None
    teacher_handled_at: datetime | None = None


class AlertStore(Protocol):
    def save(self, alert: Alert) -> None: ...

    def list_newest(self) -> tuple[Alert, ...]: ...

    def get(self, alert_id: str) -> Alert | None: ...

    def mark_handled(self, alert: Alert) -> None:
        """Keeps the two dates of the alert, and nothing else."""
        ...

    def delete_for(self, conversation_id: str) -> None: ...


class MemoryAlertStore:
    def __init__(self) -> None:
        self._items: dict[str, Alert] = {}

    def save(self, alert: Alert) -> None:
        self._items[alert.id] = alert

    def list_newest(self) -> tuple[Alert, ...]:
        return tuple(sorted(self._items.values(), key=lambda item: item.created_at, reverse=True))

    def get(self, alert_id: str) -> Alert | None:
        return self._items.get(alert_id)

    def mark_handled(self, alert: Alert) -> None:
        self._items[alert.id] = alert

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

    def new_for_admin(self) -> tuple[Alert, ...]:
        return tuple(alert for alert in self.store.list_newest() if alert.admin_handled_at is None)

    def handled_by_admin(self, alert_id: str) -> bool:
        alert = self.store.get(alert_id)
        if alert is None:
            return False
        if alert.admin_handled_at is None:
            self.store.mark_handled(replace(alert, admin_handled_at=self.clock.now()))
        return True

    def handled_by_teacher(self, alert_id: str, class_id: str) -> bool:
        alert = self.store.get(alert_id)
        if alert is None or alert.class_id != class_id:
            return False
        if alert.teacher_handled_at is None:
            self.store.mark_handled(replace(alert, teacher_handled_at=self.clock.now()))
        return True

    def delete_for(self, conversation_id: str) -> None:
        self.store.delete_for(conversation_id)

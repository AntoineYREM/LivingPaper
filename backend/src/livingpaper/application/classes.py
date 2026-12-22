"""Classes of a teacher: create, edit, close, a new code, and whether the chat of a class is on."""

import secrets
import threading
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from livingpaper.application.budgets import BudgetService
from livingpaper.application.clock import Clock
from livingpaper.application.platform_offer import OfferService
from livingpaper.application.teachers import TeacherAccount
from livingpaper.domain.classes import CODE_ALPHABET, CODE_LENGTH, name_is_valid

CHAT_TEXT_KEYS = {
    "closed": "classChat.closed",
    "teacher_disabled": "classChat.teacherDisabled",
    "class_budget": "classChat.classBudget",
    "all_classes_budget": "classChat.allClassesBudget",
    "no_class_model": "classChat.noModel",
    "no_moderation": "classChat.noModeration",
}


@dataclass(frozen=True)
class Classroom:
    id: str
    teacher_id: str
    name: str
    code: str
    book_ids: tuple[str, ...]
    closed: bool
    budget: Decimal
    informed_at: datetime
    created_at: datetime


@dataclass(frozen=True)
class ClassChatState:
    on: bool
    reason: str | None
    text_key: str


class ClassStore(Protocol):
    def try_add(self, classroom: Classroom, max_classes: int) -> bool: ...

    def get(self, class_id: str) -> Classroom | None: ...

    def by_code(self, code: str) -> Classroom | None: ...

    def of_teacher(self, teacher_id: str) -> tuple[Classroom, ...]: ...

    def list_all(self) -> tuple[Classroom, ...]: ...

    def replace(self, classroom: Classroom) -> None: ...

    def delete(self, class_id: str) -> None:
        """The class, with its books, its students and their sessions."""
        ...

    def code_taken(self, code: str) -> bool: ...


class TeacherLookup(Protocol):
    def get_account(self, teacher_id: str) -> TeacherAccount | None: ...


class ModeratorReady(Protocol):
    def ready(self) -> bool: ...


class MemoryClassStore:
    def __init__(self) -> None:
        self._classes: dict[str, Classroom] = {}
        self._lock = threading.Lock()

    def try_add(self, classroom: Classroom, max_classes: int) -> bool:
        with self._lock:
            if sum(1 for item in self._classes.values() if item.teacher_id == classroom.teacher_id) >= max_classes:
                return False
            if any(item.code == classroom.code for item in self._classes.values()):
                return False
            self._classes[classroom.id] = classroom
            return True

    def get(self, class_id: str) -> Classroom | None:
        return self._classes.get(class_id)

    def by_code(self, code: str) -> Classroom | None:
        return next((item for item in self._classes.values() if item.code == code), None)

    def of_teacher(self, teacher_id: str) -> tuple[Classroom, ...]:
        found = [item for item in self._classes.values() if item.teacher_id == teacher_id]
        return tuple(sorted(found, key=lambda item: (item.created_at, item.id)))

    def list_all(self) -> tuple[Classroom, ...]:
        return tuple(sorted(self._classes.values(), key=lambda item: (item.created_at, item.id)))

    def replace(self, classroom: Classroom) -> None:
        with self._lock:
            if classroom.id in self._classes:
                self._classes[classroom.id] = classroom

    def delete(self, class_id: str) -> None:
        with self._lock:
            self._classes.pop(class_id, None)

    def code_taken(self, code: str) -> bool:
        return any(item.code == code for item in self._classes.values())


class ClassService:
    def __init__(self, store: ClassStore, offer: OfferService, budgets: BudgetService, clock: Clock) -> None:
        self.store = store
        self.offer = offer
        self.budgets = budgets
        self.clock = clock

    def of_teacher(self, teacher_id: str) -> tuple[Classroom, ...]:
        return self.store.of_teacher(teacher_id)

    def list_all(self) -> tuple[Classroom, ...]:
        return self.store.list_all()

    def owned(self, teacher_id: str, class_id: str) -> Classroom | None:
        found = self.store.get(class_id)
        if found is None or found.teacher_id != teacher_id:
            return None
        return found

    def usable_books(self, class_id: str) -> tuple[str, ...]:
        found = self.store.get(class_id)
        if found is None:
            return ()
        return tuple(book_id for book_id in found.book_ids if self.offer.is_offered_to_classes(book_id))

    def offered_books(self) -> tuple[str, ...]:
        return self.offer.current().class_book_ids

    def create(self, teacher_id: str, name: str, book_ids: list[str], informed: bool) -> Classroom | None:
        if not informed or not name_is_valid(name):
            return None
        books = self._checked_books(book_ids)
        if books is None:
            return None
        limits = self.budgets.class_limits()
        now = self.clock.now()
        for _ in range(20):
            classroom = Classroom(
                id=secrets.token_hex(16),
                teacher_id=teacher_id,
                name=name.strip(),
                code=self._new_code(),
                book_ids=books,
                closed=False,
                budget=limits.class_per_month,
                informed_at=now,
                created_at=now,
            )
            if self.store.try_add(classroom, limits.classes_per_teacher):
                return classroom
            if len(self.store.of_teacher(teacher_id)) >= limits.classes_per_teacher:
                return None
        return None

    def update(self, teacher_id: str, class_id: str, name: str, book_ids: list[str]) -> bool:
        found = self.owned(teacher_id, class_id)
        if found is None or not name_is_valid(name):
            return False
        books = self._checked_books(book_ids)
        if books is None:
            return False
        self.store.replace(replace(found, name=name.strip(), book_ids=books))
        return True

    def close(self, teacher_id: str, class_id: str) -> bool:
        return self._set_closed(teacher_id, class_id, True)

    def reopen(self, teacher_id: str, class_id: str) -> bool:
        return self._set_closed(teacher_id, class_id, False)

    def new_code(self, teacher_id: str, class_id: str) -> str | None:
        found = self.owned(teacher_id, class_id)
        if found is None:
            return None
        for _ in range(20):
            code = self._new_code()
            if self.store.code_taken(code):
                continue
            self.store.replace(replace(found, code=code))
            return code
        return None

    def set_budget(self, class_id: str, budget: Decimal) -> bool:
        found = self.store.get(class_id)
        if found is None or budget < 0:
            return False
        self.store.replace(replace(found, budget=budget))
        return True

    def _set_closed(self, teacher_id: str, class_id: str, closed: bool) -> bool:
        found = self.owned(teacher_id, class_id)
        if found is None:
            return False
        self.store.replace(replace(found, closed=closed))
        return True

    def _checked_books(self, book_ids: list[str]) -> tuple[str, ...] | None:
        seen: list[str] = []
        for book_id in book_ids:
            if not book_id or book_id in seen:
                continue
            if not self.offer.is_offered_to_classes(book_id):
                return None
            seen.append(book_id)
        return tuple(seen)

    def _new_code(self) -> str:
        return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


class ClassChat:
    """Whether the chat of a class may start, and why not. PAPER-154 calls this before each student message."""

    def __init__(
        self,
        store: ClassStore,
        teachers: TeacherLookup,
        offer: OfferService,
        budgets: BudgetService,
        moderator: ModeratorReady,
        clock: Clock,
    ) -> None:
        self.store = store
        self.teachers = teachers
        self.offer = offer
        self.budgets = budgets
        self.moderator = moderator
        self.clock = clock

    def state(self, class_id: str) -> ClassChatState:
        found = self.store.get(class_id)
        if found is None:
            return ClassChatState(False, "closed", CHAT_TEXT_KEYS["closed"])
        teacher = self.teachers.get_account(found.teacher_id)
        if teacher is None or teacher.disabled:
            return _off("teacher_disabled")
        if found.closed:
            return _off("closed")
        self.budgets.clock = self.clock
        if self.budgets.spent_all_classes() >= self.budgets.class_limits().all_classes_per_month:
            return _off("all_classes_budget")
        if self.budgets.spent_by_class(found.id) >= found.budget:
            return _off("class_budget")
        if not self.offer.class_chat_ready():
            return _off("no_class_model")
        ready = getattr(self.moderator, "ready", None)
        if not callable(ready) or not ready():
            return _off("no_moderation")
        return ClassChatState(True, None, "")


def _off(reason: str) -> ClassChatState:
    return ClassChatState(False, reason, CHAT_TEXT_KEYS[reason])

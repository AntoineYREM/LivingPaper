"""Students of a class: join with a name, a 4-digit code, sessions, teacher actions, and the 1-year deletion."""

import hashlib
import secrets
import threading
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from livingpaper.application.classes import Classroom, ClassStore
from livingpaper.application.clock import Clock
from livingpaper.application.conversations import ConversationService
from livingpaper.domain.classes import code_is_valid as class_code_is_valid
from livingpaper.domain.students import (
    IP_LOCK_AFTER,
    IP_WINDOW_MINUTES,
    KEEP_DAYS,
    LOCK_AFTER,
    LOCK_MINUTES,
    SESSION_HOURS,
    NameProblem,
    code_is_valid,
    parse_student_name,
)

KEEP = timedelta(days=KEEP_DAYS)
LOCK = timedelta(minutes=LOCK_MINUTES)
IP_WINDOW = timedelta(minutes=IP_WINDOW_MINUTES)
SESSION = timedelta(hours=SESSION_HOURS)


class JoinOutcome(StrEnum):
    CREATED = "created"
    NEED_CODE = "need_code"
    SIGNED_IN = "signed_in"
    WRONG_CODE = "wrong_code"
    LOCKED = "locked"
    CLOSED = "closed"
    FULL = "full"
    BAD_NAME = "bad_name"
    NEED_INITIAL = "need_initial"
    UNKNOWN_CLASS = "unknown_class"
    LIMITED = "limited"


@dataclass(frozen=True)
class Student:
    id: str
    class_id: str
    name: str
    name_key: str
    code: str
    created_at: datetime
    last_message_at: datetime | None


@dataclass(frozen=True)
class StudentSession:
    id_hash: str
    student_id: str
    created_at: datetime


@dataclass(frozen=True)
class AttemptLock:
    kind: str
    lock_key: str
    failures: int
    locked_until: datetime | None


@dataclass(frozen=True)
class JoinResult:
    outcome: JoinOutcome
    student: Student | None = None
    session_id: str | None = None
    shown_code: str | None = None
    class_id: str | None = None
    name: str = ""


class StudentStore(Protocol):
    def try_add(self, student: Student, max_students: int) -> bool: ...

    def get(self, student_id: str) -> Student | None: ...

    def by_name(self, class_id: str, name_key: str) -> Student | None: ...

    def of_class(self, class_id: str) -> tuple[Student, ...]: ...

    def replace(self, student: Student) -> None: ...

    def note_message(self, student_id: str, at: datetime) -> None:
        """Writes the date alone: the name and the code may be changed by the teacher at the same moment."""

    def delete(self, student_id: str) -> None: ...

    def silent_since(self, cutoff: datetime) -> tuple[Student, ...]:
        """The students whose last message, or else creation, is not after that date."""
        ...

    def save_session(self, session: StudentSession) -> None: ...

    def session(self, id_hash: str) -> StudentSession | None: ...

    def delete_session(self, id_hash: str) -> None: ...

    def delete_sessions_of(self, student_id: str) -> None: ...

    def delete_sessions_of_class(self, class_id: str) -> None: ...

    def lock(self, kind: str, lock_key: str) -> AttemptLock | None: ...

    def save_lock(self, lock: AttemptLock) -> None: ...

    def clear_lock(self, kind: str, lock_key: str) -> None: ...


class MemoryStudentStore:
    def __init__(self) -> None:
        self._students: dict[str, Student] = {}
        self._sessions: dict[str, StudentSession] = {}
        self._locks: dict[tuple[str, str], AttemptLock] = {}
        self._gate = threading.Lock()

    def try_add(self, student: Student, max_students: int) -> bool:
        with self._gate:
            if sum(1 for item in self._students.values() if item.class_id == student.class_id) >= max_students:
                return False
            if any(item.class_id == student.class_id and item.name_key == student.name_key for item in self._students.values()):
                return False
            self._students[student.id] = student
            return True

    def get(self, student_id: str) -> Student | None:
        return self._students.get(student_id)

    def by_name(self, class_id: str, name_key: str) -> Student | None:
        return next(
            (item for item in self._students.values() if item.class_id == class_id and item.name_key == name_key),
            None,
        )

    def of_class(self, class_id: str) -> tuple[Student, ...]:
        found = [item for item in self._students.values() if item.class_id == class_id]
        return tuple(sorted(found, key=lambda item: (item.name_key, item.id)))

    def replace(self, student: Student) -> None:
        with self._gate:
            current = self._students.get(student.id)
            if current is None:
                return
            clash = any(
                item.id != student.id and item.class_id == student.class_id and item.name_key == student.name_key
                for item in self._students.values()
            )
            if clash:
                return
            self._students[student.id] = student

    def note_message(self, student_id: str, at: datetime) -> None:
        with self._gate:
            current = self._students.get(student_id)
            if current is not None:
                self._students[student_id] = replace(current, last_message_at=at)

    def delete(self, student_id: str) -> None:
        with self._gate:
            self._students.pop(student_id, None)
            self._sessions = {key: item for key, item in self._sessions.items() if item.student_id != student_id}

    def silent_since(self, cutoff: datetime) -> tuple[Student, ...]:
        return tuple(item for item in self._students.values() if (item.last_message_at or item.created_at) <= cutoff)

    def save_session(self, session: StudentSession) -> None:
        self._sessions[session.id_hash] = session

    def session(self, id_hash: str) -> StudentSession | None:
        return self._sessions.get(id_hash)

    def delete_session(self, id_hash: str) -> None:
        self._sessions.pop(id_hash, None)

    def delete_sessions_of(self, student_id: str) -> None:
        self._sessions = {key: item for key, item in self._sessions.items() if item.student_id != student_id}

    def delete_sessions_of_class(self, class_id: str) -> None:
        ids = {item.id for item in self._students.values() if item.class_id == class_id}
        self._sessions = {key: item for key, item in self._sessions.items() if item.student_id not in ids}

    def lock(self, kind: str, lock_key: str) -> AttemptLock | None:
        return self._locks.get((kind, lock_key))

    def save_lock(self, lock: AttemptLock) -> None:
        self._locks[(lock.kind, lock.lock_key)] = lock

    def clear_lock(self, kind: str, lock_key: str) -> None:
        self._locks.pop((kind, lock_key), None)


def hash_session_id(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def new_student_code() -> str:
    return f"{secrets.randbelow(10_000):04d}"


class StudentService:
    def __init__(
        self,
        store: StudentStore,
        classes: ClassStore,
        conversations: ConversationService,
        clock: Clock,
        max_students: object,
    ) -> None:
        self.store = store
        self.classes = classes
        self.conversations = conversations
        self.clock = clock
        self._max_students = max_students
        self._flight_lock = threading.Lock()
        self._in_flight: set[str] = set()
        self._hits: list[tuple[str, datetime]] = []

    def max_students(self) -> int:
        limits = getattr(self._max_students, "class_limits", None)
        if callable(limits):
            return int(limits().students_per_class)
        return 40

    def of_class(self, class_id: str) -> tuple[Student, ...]:
        return self.store.of_class(class_id)

    def get(self, student_id: str) -> Student | None:
        return self.store.get(student_id)

    def join(self, class_code: str, name: str, ip_hash: str) -> JoinResult:
        self.purge()
        if self._ip_locked(ip_hash):
            return JoinResult(JoinOutcome.LIMITED)
        parsed = parse_student_name(name)
        if parsed == NameProblem.INITIAL:
            return JoinResult(JoinOutcome.NEED_INITIAL, name=name)
        if not isinstance(parsed, tuple):
            return JoinResult(JoinOutcome.BAD_NAME, name=name)
        stored_name, name_key = parsed
        classroom = self._open_class(class_code)
        if classroom is None:
            return self._no_class(class_code, stored_name, ip_hash)
        found = self.store.by_name(classroom.id, name_key)
        if found is not None:
            if self._name_locked(classroom.id, name_key):
                return JoinResult(JoinOutcome.LOCKED, class_id=classroom.id, name=found.name)
            return JoinResult(JoinOutcome.NEED_CODE, student=found, class_id=classroom.id, name=found.name)
        created = self._create(classroom.id, stored_name, name_key)
        if created is None:
            again = self.store.by_name(classroom.id, name_key)
            if again is not None:
                return JoinResult(JoinOutcome.NEED_CODE, student=again, class_id=classroom.id, name=again.name)
            return JoinResult(JoinOutcome.FULL, class_id=classroom.id, name=stored_name)
        session_id = self._open_session(created.id)
        return JoinResult(
            JoinOutcome.CREATED,
            student=created,
            session_id=session_id,
            shown_code=created.code,
            class_id=classroom.id,
            name=created.name,
        )

    def enter(self, class_code: str, name: str, code: str, ip_hash: str) -> JoinResult:
        self.purge()
        if self._ip_locked(ip_hash):
            return JoinResult(JoinOutcome.LIMITED)
        parsed = parse_student_name(name)
        if not isinstance(parsed, tuple):
            self._fail_ip(ip_hash)
            return JoinResult(JoinOutcome.BAD_NAME, name=name)
        stored_name, name_key = parsed
        classroom = self._open_class(class_code)
        if classroom is None:
            return self._no_class(class_code, stored_name, ip_hash)
        found = self.store.by_name(classroom.id, name_key)
        if found is None:
            self._fail_ip(ip_hash)
            return JoinResult(JoinOutcome.UNKNOWN_CLASS, name=stored_name)
        if self._name_locked(classroom.id, name_key):
            return JoinResult(JoinOutcome.LOCKED, class_id=classroom.id, name=found.name)
        if not code_is_valid(code.strip()) or not secrets.compare_digest(found.code, code.strip()):
            self._fail_name(classroom.id, name_key)
            self._fail_ip(ip_hash)
            if self._name_locked(classroom.id, name_key):
                return JoinResult(JoinOutcome.LOCKED, class_id=classroom.id, name=found.name)
            return JoinResult(JoinOutcome.WRONG_CODE, student=found, class_id=classroom.id, name=found.name)
        self.store.clear_lock("name", f"{classroom.id}:{name_key}")
        session_id = self._open_session(found.id)
        return JoinResult(JoinOutcome.SIGNED_IN, student=found, session_id=session_id, class_id=classroom.id, name=found.name)

    def session_student(self, session_id: str | None) -> Student | None:
        if not session_id:
            return None
        found = self.store.session(hash_session_id(session_id))
        if found is None:
            return None
        if found.created_at + SESSION <= self.clock.now():
            self.store.delete_session(found.id_hash)
            return None
        student = self.store.get(found.student_id)
        if student is None:
            self.store.delete_session(found.id_hash)
            return None
        classroom = self.classes.get(student.class_id)
        if classroom is None:
            self.store.delete_sessions_of(student.id)
            return None
        return student

    def sign_out(self, session_id: str | None) -> None:
        if session_id:
            self.store.delete_session(hash_session_id(session_id))

    def create_ahead(self, class_id: str, names: list[str]) -> tuple[Student, ...] | str:
        """All the names or none: a line that cannot be used creates nobody, so the teacher corrects the list and sends it again."""
        wanted: dict[str, str] = {}
        for raw in names:
            if not raw.strip():
                continue
            parsed = parse_student_name(raw)
            if not isinstance(parsed, tuple):
                return NameProblem.INITIAL if parsed == NameProblem.INITIAL else NameProblem.INVALID
            stored_name, name_key = parsed
            wanted.setdefault(name_key, stored_name)
        present = {student.name_key for student in self.store.of_class(class_id)}
        missing = {key: name for key, name in wanted.items() if key not in present}
        if len(present) + len(missing) > self.max_students():
            return "full"
        created: list[Student] = []
        for name_key, stored_name in missing.items():
            student = self._create(class_id, stored_name, name_key)
            if student is not None:
                created.append(student)
        return tuple(created)

    def rename(self, class_id: str, student_id: str, name: str) -> str | None:
        student = self.store.get(student_id)
        if student is None or student.class_id != class_id:
            return NameProblem.INVALID
        parsed = parse_student_name(name)
        if parsed == NameProblem.INITIAL:
            return NameProblem.INITIAL
        if not isinstance(parsed, tuple):
            return NameProblem.INVALID
        stored_name, name_key = parsed
        other = self.store.by_name(class_id, name_key)
        if other is not None and other.id != student_id:
            return "taken"
        self.store.replace(replace(student, name=stored_name, name_key=name_key))
        return None

    def new_code(self, class_id: str, student_id: str) -> str | None:
        student = self.store.get(student_id)
        if student is None or student.class_id != class_id:
            return None
        code = new_student_code()
        self.store.replace(replace(student, code=code))
        self.store.delete_sessions_of(student_id)
        return code

    def remove(self, class_id: str, student_id: str) -> bool:
        student = self.store.get(student_id)
        if student is None or student.class_id != class_id:
            return False
        self._delete_student(student)
        return True

    def note_message(self, student_id: str) -> None:
        self.store.note_message(student_id, self.clock.now())

    def end_class_sessions(self, class_id: str) -> None:
        self.store.delete_sessions_of_class(class_id)

    def end_teacher_sessions(self, teacher_id: str) -> None:
        for classroom in self.classes.of_teacher(teacher_id):
            self.store.delete_sessions_of_class(classroom.id)

    def purge(self) -> int:
        cutoff = self.clock.now() - KEEP
        silent = self.store.silent_since(cutoff)
        for student in silent:
            self._delete_student(student)
        # A student who still writes loses the conversations left for a year, as the privacy page says.
        self.conversations.delete_student_conversations_before(cutoff)
        return len(silent)

    def allow_message(self, student_id: str, per_hour: int) -> bool:
        since = self.clock.now() - timedelta(hours=1)
        self._hits = [(key, at) for key, at in self._hits if at >= since]
        return sum(1 for key, at in self._hits if key == student_id) < per_hour

    def record_message(self, student_id: str) -> None:
        self._hits.append((student_id, self.clock.now()))

    def begin_reply(self, student_id: str) -> bool:
        with self._flight_lock:
            if student_id in self._in_flight:
                return False
            self._in_flight.add(student_id)
            return True

    def end_reply(self, student_id: str) -> None:
        with self._flight_lock:
            self._in_flight.discard(student_id)

    def _create(self, class_id: str, name: str, name_key: str) -> Student | None:
        student = Student(
            id=secrets.token_hex(16),
            class_id=class_id,
            name=name,
            name_key=name_key,
            code=new_student_code(),
            created_at=self.clock.now(),
            last_message_at=None,
        )
        if self.store.try_add(student, self.max_students()):
            return student
        return None

    def _open_session(self, student_id: str) -> str:
        session_id = secrets.token_urlsafe(32)
        self.store.save_session(StudentSession(hash_session_id(session_id), student_id, self.clock.now()))
        return session_id

    def _open_class(self, class_code: str) -> Classroom | None:
        code = class_code.strip().upper()
        if not class_code_is_valid(code):
            return None
        classroom = self.classes.by_code(code)
        if classroom is None or classroom.closed:
            return None
        return classroom

    def _no_class(self, class_code: str, name: str, ip_hash: str) -> JoinResult:
        """A closed class is not a guess: a whole class that arrives before the teacher reopened it must not lock the school."""
        code = class_code.strip().upper()
        if class_code_is_valid(code) and self.classes.by_code(code) is not None:
            return JoinResult(JoinOutcome.CLOSED, name=name)
        self._fail_ip(ip_hash)
        return JoinResult(JoinOutcome.UNKNOWN_CLASS, name=name)

    def _delete_student(self, student: Student) -> None:
        for conversation in self.conversations.of_student(student.id):
            self.conversations.delete(conversation.id)
        self.store.clear_lock("name", f"{student.class_id}:{student.name_key}")
        self.store.delete(student.id)

    def _name_locked(self, class_id: str, name_key: str) -> bool:
        return self._locked("name", f"{class_id}:{name_key}")

    def _ip_locked(self, ip_hash: str) -> bool:
        found = self.store.lock("ip", ip_hash)
        if found is None or found.locked_until is None:
            return False
        if found.locked_until <= self.clock.now():
            self.store.clear_lock("ip", ip_hash)
            return False
        return found.failures >= IP_LOCK_AFTER

    def _locked(self, kind: str, lock_key: str) -> bool:
        found = self.store.lock(kind, lock_key)
        if found is None or found.locked_until is None:
            return False
        if found.locked_until <= self.clock.now():
            self.store.clear_lock(kind, lock_key)
            return False
        return True

    def _fail_name(self, class_id: str, name_key: str) -> None:
        self._fail("name", f"{class_id}:{name_key}", LOCK_AFTER)

    def _fail_ip(self, ip_hash: str) -> None:
        now = self.clock.now()
        found = self.store.lock("ip", ip_hash)
        if found is None or found.locked_until is None or found.locked_until <= now:
            failures = 1
            window_end = now + IP_WINDOW
        else:
            failures = found.failures + 1
            window_end = found.locked_until
        locked_until = now + LOCK if failures >= IP_LOCK_AFTER else window_end
        self.store.save_lock(AttemptLock("ip", ip_hash, failures, locked_until))

    def _fail(self, kind: str, lock_key: str, after: int) -> None:
        found = self.store.lock(kind, lock_key)
        failures = 1 if found is None else found.failures + 1
        locked_until = self.clock.now() + LOCK if failures >= after else None
        self.store.save_lock(AttemptLock(kind, lock_key, failures, locked_until))

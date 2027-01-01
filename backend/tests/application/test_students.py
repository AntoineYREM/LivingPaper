"""Joining a class, unique names, locks, teacher actions, and deletion after a year."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from livingpaper.application.classes import Classroom, MemoryClassStore
from livingpaper.application.conversations import ConversationService, MemoryConversationStore
from livingpaper.application.students import JoinOutcome, MemoryStudentStore, Student, StudentService
from livingpaper.domain.students import fold_name


class FrozenClock:
    def __init__(self) -> None:
        self._now = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, **delta: float) -> None:
        self._now = self._now + timedelta(**delta)


class Limits:
    def class_limits(self) -> object:
        return type("L", (), {"students_per_class": 40})()


def _service() -> tuple[StudentService, MemoryClassStore, FrozenClock, ConversationService]:
    clock = FrozenClock()
    classes = MemoryClassStore()
    classroom = Classroom(
        id="c" * 32,
        teacher_id="t" * 32,
        name="4e B",
        code="K7M4QX",
        book_ids=("alice",),
        closed=False,
        budget=__import__("decimal").Decimal("2"),
        informed_at=clock.now(),
        created_at=clock.now(),
    )
    classes.try_add(classroom, 10)
    conversations = ConversationService(MemoryConversationStore(), clock)
    students = StudentService(MemoryStudentStore(), classes, conversations, clock, Limits())
    return students, classes, clock, conversations


def test_a_new_name_creates_the_student_and_shows_a_code() -> None:
    students, _classes, _clock, _conversations = _service()

    result = students.join("K7M4QX", "Julie M.", "ip")

    assert result.outcome == JoinOutcome.CREATED
    assert result.shown_code is not None and len(result.shown_code) == 4
    assert result.session_id is not None
    assert students.of_class("c" * 32)[0].name_key == fold_name("Julie M.")


def test_a_known_name_asks_for_the_code() -> None:
    students, _classes, _clock, _conversations = _service()
    created = students.join("K7M4QX", "Julie M.", "ip")

    again = students.join("k7m4qx", "julie  m", "ip")
    entered = students.enter("K7M4QX", "Julie M.", created.shown_code or "", "ip")

    assert again.outcome == JoinOutcome.NEED_CODE
    assert entered.outcome == JoinOutcome.SIGNED_IN


def test_five_wrong_codes_lock_the_name_for_fifteen_minutes() -> None:
    students, _classes, clock, _conversations = _service()
    students.join("K7M4QX", "Julie M.", "ip")
    for _ in range(5):
        students.enter("K7M4QX", "Julie M.", "0000", "other")

    locked = students.enter("K7M4QX", "Julie M.", "0000", "other")
    clock.advance(minutes=15)
    opened = students.join("K7M4QX", "Julie M.", "other")

    assert locked.outcome == JoinOutcome.LOCKED
    assert opened.outcome == JoinOutcome.NEED_CODE


def test_two_posts_of_the_same_new_name_keep_one_student() -> None:
    students, _classes, _clock, _conversations = _service()

    first = students.join("K7M4QX", "Julie M.", "a")
    second = students.join("K7M4QX", "Julie M.", "b")

    assert first.outcome == JoinOutcome.CREATED
    assert second.outcome == JoinOutcome.NEED_CODE
    assert len(students.of_class("c" * 32)) == 1


def test_a_student_is_deleted_a_year_after_the_last_message() -> None:
    students, _classes, clock, conversations = _service()
    created = students.join("K7M4QX", "Julie M.", "ip")
    assert created.student is not None
    conversations.record_user_message(
        "d" * 32, created.student.id, "alice", 1, "Alice", "Alice", "Hello", student_id=created.student.id, class_id="c" * 32
    )
    students.note_message(created.student.id)
    clock.advance(days=365)

    removed = students.purge()

    assert removed == 1
    assert students.of_class("c" * 32) == ()
    assert conversations.get("d" * 32) is None


def test_a_student_who_never_wrote_is_deleted_a_year_after_creation() -> None:
    students, _classes, clock, _conversations = _service()
    students.create_ahead("c" * 32, ["Paul D."])
    clock.advance(days=365)

    assert students.purge() == 1
    assert students.of_class("c" * 32) == ()


def test_failed_class_codes_lock_the_ip_but_successful_entries_do_not() -> None:
    students, _classes, clock, _conversations = _service()
    names = [f"Ann {letter}." for letter in "ABCDEFGHJKLMNPQRSTUV"]
    for name in names:
        assert students.join("K7M4QX", name, "school").outcome == JoinOutcome.CREATED
    for _ in range(19):
        assert students.join("ZZZZZZ", "Bob B.", "school").outcome == JoinOutcome.UNKNOWN_CLASS
    still_open = students.join("K7M4QX", "Cora C.", "school")
    for _ in range(20):
        students.join("ZZZZZZ", "Bob B.", "other")
    locked = students.join("K7M4QX", "Dana D.", "other")
    clock.advance(minutes=15)
    opened = students.join("K7M4QX", "Dana D.", "other")

    assert still_open.outcome == JoinOutcome.CREATED
    assert locked.outcome == JoinOutcome.LIMITED
    assert opened.outcome == JoinOutcome.CREATED


def test_a_success_does_not_reset_ip_failures_and_old_failures_leave_the_window() -> None:
    students, _classes, clock, _conversations = _service()
    created = students.join("K7M4QX", "Julie M.", "school")
    for _ in range(10):
        students.join("ZZZZZZ", "Bob B.", "guess")
    again = students.enter("K7M4QX", "Julie M.", created.shown_code or "", "guess")
    for _ in range(10):
        students.join("ZZZZZZ", "Bob B.", "guess")
    locked = students.join("K7M4QX", "Paul D.", "guess")
    for _ in range(19):
        students.join("ZZZZZZ", "Bob B.", "later")
    clock.advance(minutes=15)
    for _ in range(19):
        students.join("ZZZZZZ", "Bob B.", "later")
    still = students.join("K7M4QX", "Lea B.", "later")

    assert again.outcome == JoinOutcome.SIGNED_IN
    assert locked.outcome == JoinOutcome.LIMITED
    assert still.outcome == JoinOutcome.CREATED


def test_a_student_session_is_refused_after_twelve_hours() -> None:
    students, _classes, clock, _conversations = _service()
    created = students.join("K7M4QX", "Julie M.", "ip")
    assert created.session_id is not None
    clock.advance(hours=11)
    still = students.session_student(created.session_id)
    clock.advance(hours=1)
    expired = students.session_student(created.session_id)

    assert still is not None
    assert expired is None
    assert students.session_student(created.session_id) is None


def test_closing_the_class_keeps_the_session_until_the_next_message() -> None:
    students, classes, _clock, _conversations = _service()
    created = students.join("K7M4QX", "Julie M.", "ip")
    classroom = classes.get("c" * 32)
    assert classroom is not None and created.session_id is not None
    classes.replace(
        Classroom(
            id=classroom.id,
            teacher_id=classroom.teacher_id,
            name=classroom.name,
            code=classroom.code,
            book_ids=classroom.book_ids,
            closed=True,
            budget=classroom.budget,
            informed_at=classroom.informed_at,
            created_at=classroom.created_at,
        )
    )

    still = students.session_student(created.session_id)

    assert still is not None
    assert still.name.startswith("Julie")


def test_a_conversation_left_for_a_year_is_deleted_while_its_student_still_writes() -> None:
    students, _classes, clock, conversations = _service()
    julie = students.join("K7M4QX", "Julie M.", "ip").student
    assert julie is not None
    conversations.record_user_message("d" * 32, julie.id, "alice", 1, "Alice", "Alice", "Hello", student_id=julie.id)
    conversations.record_user_message("e" * 32, "visitor", "alice", 1, "Alice", "Alice", "Hello")
    clock.advance(days=364)
    conversations.record_user_message("f" * 32, julie.id, "alice", 1, "Alice", "Alice", "Again", student_id=julie.id)
    students.note_message(julie.id)
    clock.advance(days=1)

    students.purge()

    assert students.get(julie.id) is not None
    assert conversations.get("d" * 32) is None
    assert conversations.get("e" * 32) is not None
    assert conversations.get("f" * 32) is not None


def test_a_closed_class_is_said_closed_and_does_not_lock_the_school() -> None:
    students, classes, _clock, _conversations = _service()
    code = students.join("K7M4QX", "Julie M.", "school").shown_code or ""
    classroom = classes.get("c" * 32)
    assert classroom is not None
    classes.replace(replace(classroom, closed=True))

    joined = [students.join("K7M4QX", "Paul D.", "school").outcome for _ in range(25)]
    entered = students.enter("K7M4QX", "Julie M.", code, "school")
    classes.replace(classroom)

    assert set(joined) == {JoinOutcome.CLOSED}
    assert entered.outcome == JoinOutcome.CLOSED
    assert students.join("K7M4QX", "Paul D.", "school").outcome == JoinOutcome.CREATED


def test_a_code_with_digits_of_another_alphabet_is_a_wrong_code() -> None:
    students, _classes, _clock, _conversations = _service()
    students.join("K7M4QX", "Julie M.", "ip")

    assert students.enter("K7M4QX", "Julie M.", "\u0661\u0662\u0663\u0664", "ip").outcome == JoinOutcome.WRONG_CODE


def test_a_list_of_names_creates_everyone_or_nobody() -> None:
    students, _classes, _clock, _conversations = _service()

    refused = students.create_ahead("c" * 32, ["Paul D.", "Lea Bernard"])
    nobody = students.of_class("c" * 32)
    too_many = students.create_ahead("c" * 32, [f"Ann {a}{b}." for a in "ABCDEFG" for b in "ABCDEF"])
    created = students.create_ahead("c" * 32, ["Paul D.", "", "paul d", "Lea B."])

    assert refused == "initial"
    assert nobody == ()
    assert too_many == "full"
    assert not isinstance(created, str) and [item.name for item in created] == ["Paul D.", "Lea B."]


class WholeRowIsNotWritten(MemoryStudentStore):
    def replace(self, student: Student) -> None:
        raise AssertionError("Writing the whole student could bring back a code the teacher changed at the same moment.")


def test_a_message_writes_its_date_and_never_the_code_of_the_student() -> None:
    students, _classes, clock, _conversations = _service()
    store = WholeRowIsNotWritten()
    students.store = store
    assert store.try_add(Student("s" * 32, "c" * 32, "Julie M.", "julie m.", "1234", clock.now(), None), 40)

    students.note_message("s" * 32)

    saved = store.get("s" * 32)
    assert saved is not None and saved.code == "1234"
    assert saved.last_message_at == clock.now()

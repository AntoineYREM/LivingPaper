"""Every store of the database writes and reads back, on SQLite and, in the CI, on SQL Server. The dates have microseconds, as those
of the real clock: SQL Server refuses them in the text of a DATETIME."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import Engine, text

from livingpaper.application.alerts import Alert
from livingpaper.application.classes import Classroom
from livingpaper.application.clock import SystemClock
from livingpaper.application.conversations import ConversationService, StoredConversation, StoredMessage
from livingpaper.application.removal import remove_teacher
from livingpaper.application.students import AttemptLock, Student, StudentSession
from livingpaper.application.teachers import TeacherAccount, TeacherRequest, TeacherSession
from livingpaper.domain.costs import CostLine
from livingpaper.persistence.database import migrate, open_sessions
from livingpaper.persistence.sql_alert_store import SqlAlertStore
from livingpaper.persistence.sql_class_store import SqlClassStore
from livingpaper.persistence.sql_conversation_store import SqlConversationStore
from livingpaper.persistence.sql_cost_store import SqlCostStore
from livingpaper.persistence.sql_link_tokens import SqlLinkTokens
from livingpaper.persistence.sql_old_rows import forget_old_rows
from livingpaper.persistence.sql_student_store import SqlStudentStore
from livingpaper.persistence.sql_teacher_store import SqlTeacherStore

NOW = datetime(2026, 6, 15, 12, 0, 0, 123456, tzinfo=UTC)
TEACHER = TeacherAccount("t" * 32, "Ada", "ada@example.com", "West", "hash", "fr", False, NOW)
CLASSROOM = Classroom("c" * 32, TEACHER.id, "4e B", "K7M4QX", ("alice",), False, Decimal("2"), NOW, NOW)
JULIE = Student("s" * 32, CLASSROOM.id, "Julie M.", "julie m.", "0042", NOW, None)


def _conversation(name: str, at: datetime, student_id: str | None = None) -> StoredConversation:
    messages = (StoredMessage("user", "Bonjour, l\u2019été", at), StoredMessage("assistant", "Hello", at))
    return StoredConversation(name * 32, "v", "alice", 1, "Alice", "Alice", at, at, messages, student_id=student_id)


def _line(at: datetime, cost: str, class_id: str | None = None, visitor: str = "v", ip: str = "ip") -> CostLine:
    return CostLine(at, at.date().isoformat(), visitor, ip, "reply", "m", 1, 0, 1, Decimal(cost), class_id)


def _with_julie(engine: Engine) -> SqlStudentStore:
    migrate(engine)
    sessions = open_sessions(engine)
    SqlTeacherStore(sessions).add_account(TEACHER)
    assert SqlClassStore(sessions).try_add(CLASSROOM, 10)
    students = SqlStudentStore(sessions)
    assert students.try_add(JULIE, 40)
    return students


def _near(found: datetime | None, expected: datetime) -> bool:
    return found is not None and abs(found - expected) < timedelta(milliseconds=5)


def test_a_teacher_a_class_and_a_student_are_read_back(engine: Engine) -> None:
    students = _with_julie(engine)
    teachers = SqlTeacherStore(open_sessions(engine))
    teachers.add_request(TeacherRequest("r" * 32, "Bea", "bea@example.com", "East", "en", NOW))
    teachers.create_session(TeacherSession("h" * 64, TEACHER.id, NOW))
    students.replace(replace(JULIE, last_message_at=NOW))
    students.save_session(StudentSession("k" * 64, JULIE.id, NOW))
    students.save_lock(AttemptLock("name", "key", 1, NOW))
    session = teachers.get_session("h" * 64)
    julie = students.get(JULIE.id)
    lock = students.lock("name", "key")

    assert session is not None and _near(session.expires_at, NOW)
    assert julie is not None and _near(julie.last_message_at, NOW)
    assert lock is not None and _near(lock.locked_until, NOW)
    assert len(teachers.list_requests()) == 1


def test_noting_a_message_changes_only_its_date(engine: Engine) -> None:
    students = _with_julie(engine)

    students.note_message(JULIE.id, NOW)

    julie = students.get(JULIE.id)
    assert julie is not None and _near(julie.last_message_at, NOW)
    assert replace(julie, last_message_at=None, created_at=JULIE.created_at) == replace(JULIE, last_message_at=None)


def test_five_failures_lock_the_sign_in(engine: Engine) -> None:
    migrate(engine)
    store = SqlTeacherStore(open_sessions(engine))
    for _ in range(5):
        store.record_failure("t-ip", "hash", NOW)

    assert store.is_locked("t-ip", "hash", NOW)
    assert not store.is_locked("t-ip", "hash", NOW + timedelta(minutes=16))


def test_the_conversations_of_a_student_come_with_their_messages(engine: Engine) -> None:
    migrate(engine)
    store = SqlConversationStore(open_sessions(engine))
    store.save(_conversation("a", NOW, JULIE.id))
    store.save(_conversation("b", NOW + timedelta(minutes=1), JULIE.id))
    store.save(_conversation("d", NOW))

    found = store.of_student(JULIE.id)

    assert [item.id for item in found] == ["b" * 32, "a" * 32]
    assert [message.content for message in found[0].messages] == ["Bonjour, l\u2019été", "Hello"]
    assert len(store.list_newest()) == 3
    assert store.student_ids_before(NOW + timedelta(seconds=1)) == ("a" * 32,)


def test_an_alert_is_read_back(engine: Engine) -> None:
    migrate(engine)
    sessions = open_sessions(engine)
    SqlConversationStore(sessions).save(_conversation("a", NOW))
    store = SqlAlertStore(sessions)
    store.save(Alert("e" * 32, "a" * 32, "text", ("self-harm",), NOW))

    assert _near(store.list_newest()[0].created_at, NOW)


def test_the_spending_is_added_by_day_visitor_address_class_and_month(engine: Engine) -> None:
    migrate(engine)
    store = SqlCostStore(open_sessions(engine))
    store.add_line(_line(NOW, "0.1"))
    store.add_line(_line(NOW, "0.2", visitor="other"))
    store.add_line(_line(NOW - timedelta(days=1), "0.4"))
    store.add_line(_line(NOW, "1.1", "c1", "", ""))
    store.add_line(_line(NOW, "1.2", "c2", "", ""))
    store.add_line(_line(NOW - timedelta(days=31), "5", "c1", "", ""))

    assert store.spent_on("2026-06-15") == Decimal("0.3")
    assert store.spent_by_visitor("2026-06-15", "v") == Decimal("0.1")
    assert store.spent_by_ip("2026-06-15", "ip") == Decimal("0.3")
    assert store.spent_by_class("2026-06", "c1") == Decimal("1.1")
    assert store.spent_by_all_classes("2026-06") == Decimal("2.3")


def test_the_hash_of_an_address_leaves_the_costs_after_thirty_days(engine: Engine) -> None:
    migrate(engine)
    store = SqlCostStore(open_sessions(engine))
    store.add_line(_line(NOW - timedelta(days=31), "0.1"))
    store.add_line(_line(NOW, "0.2"))
    store.record_message("ip", NOW)
    store.remember_ip("ip", NOW)

    store.forget_ips_before(NOW - timedelta(days=30))

    assert [(line.ip_hash, line.cost) for line in store.lines()] == [("", Decimal("0.1")), ("ip", Decimal("0.2"))]
    assert store.messages_since("ip", NOW - timedelta(hours=1)) == 1


def test_students_silent_for_a_year_are_found(engine: Engine) -> None:
    students = _with_julie(engine)

    assert students.silent_since(NOW - timedelta(days=1)) == ()
    assert [item.id for item in students.silent_since(NOW + timedelta(seconds=1))] == [JULIE.id]


def test_ended_sessions_old_locks_and_old_links_are_forgotten(engine: Engine) -> None:
    students = _with_julie(engine)
    sessions = open_sessions(engine)
    teachers = SqlTeacherStore(sessions)
    links = SqlLinkTokens(sessions)
    teachers.create_session(TeacherSession("o" * 64, TEACHER.id, NOW - timedelta(days=1)))
    teachers.create_session(TeacherSession("n" * 64, TEACHER.id, NOW + timedelta(days=1)))
    students.save_session(StudentSession("o" * 64, JULIE.id, NOW - timedelta(hours=13)))
    students.save_session(StudentSession("n" * 64, JULIE.id, NOW - timedelta(hours=1)))
    teachers.record_failure("t-ip", "old", NOW - timedelta(days=31))
    teachers.record_failure("t-ip", "new", NOW)
    links.replace("invitation", "old@example.com", "1" * 64, NOW - timedelta(days=31))
    links.replace("invitation", "new@example.com", "2" * 64, NOW + timedelta(days=1))

    forget_old_rows(sessions, NOW)

    assert teachers.get_session("o" * 64) is None and teachers.get_session("n" * 64) is not None
    assert students.session("o" * 64) is None and students.session("n" * 64) is not None
    assert links.inspect("1" * 64, NOW).status == "unknown"
    assert links.consume("2" * 64, NOW).status == "ok"
    with sessions() as session:
        assert [row[0] for row in session.execute(text("SELECT lock_key FROM sign_in_lock"))] == ["new"]


def test_each_reader_marks_an_alert_as_handled(engine: Engine) -> None:
    migrate(engine)
    SqlConversationStore(open_sessions(engine)).save(_conversation("g", NOW))
    alerts = SqlAlertStore(open_sessions(engine))
    alert = Alert("j" * 32, "g" * 32, "Help", ("self-harm",), NOW)
    alerts.save(alert)
    alerts.mark_handled(replace(alert, admin_handled_at=NOW))
    # Read before the admin's date was written: it must not take that date away.
    alerts.mark_handled(replace(alert, teacher_handled_at=NOW + timedelta(hours=1)))
    found = alerts.get(alert.id)

    assert found is not None and _near(found.admin_handled_at, NOW) and _near(found.teacher_handled_at, NOW + timedelta(hours=1))
    assert alerts.get("unknown") is None


def test_the_conversations_come_a_page_at_a_time_and_the_recent_costs_alone(engine: Engine) -> None:
    migrate(engine)
    store = SqlConversationStore(open_sessions(engine))
    costs = SqlCostStore(open_sessions(engine))
    for index, name in enumerate("abcde"):
        store.save(_conversation(name, NOW + timedelta(minutes=index)))
    for age, class_id in ((0, None), (0, "c" * 32), (9, None)):
        costs.add_line(_line(NOW - timedelta(days=age), "0.25", class_id))
    pages = [store.page(start, 2) for start in (0, 2, 4, 6)]

    assert ["".join(item.id[0] for item in page) for page in pages] == ["ed", "cb", "a", ""]
    assert pages[0][0].messages == () and _near(pages[0][0].updated_at, NOW + timedelta(minutes=4))
    assert costs.public_costs_since("2026-06-10") == [("2026-06-15", "v", Decimal("0.25"))]


def test_a_request_is_answered_once(engine: Engine) -> None:
    migrate(engine)
    teachers = SqlTeacherStore(open_sessions(engine))
    teachers.add_request(TeacherRequest("r" * 32, "Bea", "bea@example.com", "East", "en", NOW))

    assert [teachers.delete_request("r" * 32) for _ in range(2)] == [True, False]


def test_a_class_and_an_account_are_deleted_with_what_they_hold(engine: Engine) -> None:
    students = _with_julie(engine)
    sessions = open_sessions(engine)
    classes, conversations = SqlClassStore(sessions), ConversationService(SqlConversationStore(sessions), SystemClock())
    conversations.store.save(replace(_conversation("a", NOW, JULIE.id), class_id=CLASSROOM.id))
    SqlAlertStore(sessions).save(Alert("j" * 32, "a" * 32, "Help", ("self-harm",), NOW, CLASSROOM.id))
    students.save_session(StudentSession("k" * 64, JULIE.id, NOW))
    remove_teacher(SqlTeacherStore(sessions), classes, conversations, TEACHER.id)

    assert SqlTeacherStore(sessions).get_account(TEACHER.id) is None
    assert classes.get(CLASSROOM.id) is None and students.get(JULIE.id) is None
    assert conversations.list_newest() == () and SqlAlertStore(sessions).list_newest() == ()

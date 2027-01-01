"""Teacher requests, approval, sessions, disable, and password reset, with the ports faked."""

from datetime import UTC, datetime, timedelta

from livingpaper.application.admin_account import hash_session_id
from livingpaper.application.mail import MailError
from livingpaper.application.mail_service import MailService
from livingpaper.application.teacher_account import (
    RequestResult,
    approve_request,
    disable_teacher,
    enable_teacher,
    notify_admin_of_request,
    request_teacher_account,
    reset_teacher_password,
    send_invitation,
    send_reset,
    set_password_from_link,
    teacher_session_is_valid,
    teacher_sign_in,
)
from livingpaper.infrastructure.argon2_passwords import Argon2Passwords
from livingpaper.web.config import Settings
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.mail_texts import CatalogMailTexts
from tests.mail_fakes import FrozenClock, MemoryLinkTokens, RecordingMailer
from tests.teacher_fakes import MemoryAdmin, MemoryTeacherStore

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
ADMIN = "owner@example.com"
DUMMY = Argon2Passwords().hash("not-the-teacher-password")


def _mail(mailer: RecordingMailer | None = None) -> tuple[MailService, RecordingMailer]:
    mailer = mailer or RecordingMailer()
    catalog = TranslationCatalog.load(Settings().translations_directory)
    service = MailService(mailer, MemoryLinkTokens(), CatalogMailTexts(catalog), FrozenClock(NOW), "https://books.example")
    return service, mailer


def test_a_new_request_is_kept_and_the_admin_is_mailed() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    admin = MemoryAdmin(ADMIN)

    outcome = request_teacher_account(store, admin, FrozenClock(NOW), "Ada", "ada@example.com", "West", "en")
    assert outcome.created is not None
    notify_admin_of_request(mail, ADMIN, outcome.created)

    assert outcome.result == RequestResult.ACCEPTED
    assert store.request_by_email("ada@example.com") is not None
    assert len(mailer.sent) == 1
    assert mailer.sent[0].to == ADMIN
    assert "https://books.example/admin/teacher-requests" in mailer.sent[0].body


def test_the_admin_email_creates_no_request_and_sends_nothing() -> None:
    store = MemoryTeacherStore()
    _mail_service, mailer = _mail()

    outcome = request_teacher_account(store, MemoryAdmin(ADMIN), FrozenClock(NOW), "Owner", ADMIN, "West", "en")

    assert outcome.result == RequestResult.ACCEPTED
    assert outcome.created is None
    assert store.list_requests() == ()
    assert mailer.sent == []


def test_a_duplicate_request_or_an_existing_account_creates_nothing_and_sends_nothing() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    admin = MemoryAdmin(ADMIN)
    request_teacher_account(store, admin, FrozenClock(NOW), "Ada", "ada@example.com", "West", "en")
    mailer.sent.clear()

    again = request_teacher_account(store, admin, FrozenClock(NOW), "Ada", "ada@example.com", "West", "en")
    approve_request(store, mail, FrozenClock(NOW), store.list_requests()[0].id)
    mailer.sent.clear()
    existing = request_teacher_account(store, admin, FrozenClock(NOW), "Ada", "ada@example.com", "West", "en")

    assert again.result == RequestResult.ACCEPTED
    assert again.created is None
    assert existing.result == RequestResult.ACCEPTED
    assert existing.created is None
    assert len(store.list_requests()) == 0
    assert mailer.sent == []


def test_a_failing_mailer_still_keeps_the_request() -> None:
    store = MemoryTeacherStore()

    class Broken:
        def send(self, mail: object) -> None:
            raise MailError("down")

    catalog = TranslationCatalog.load(Settings().translations_directory)
    mail = MailService(Broken(), MemoryLinkTokens(), CatalogMailTexts(catalog), FrozenClock(NOW), "https://books.example")
    outcome = request_teacher_account(store, MemoryAdmin(ADMIN), FrozenClock(NOW), "Ada", "ada@example.com", "West", "en")
    assert outcome.created is not None
    notify_admin_of_request(mail, ADMIN, outcome.created)

    assert outcome.result == RequestResult.ACCEPTED
    assert store.request_by_email("ada@example.com") is not None


def test_approving_creates_the_account_and_sends_the_invitation() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    request_teacher_account(store, MemoryAdmin(ADMIN), FrozenClock(NOW), "Ada", "ada@example.com", "West", "fr")
    request_id = store.list_requests()[0].id
    mailer.sent.clear()

    sent = approve_request(store, mail, FrozenClock(NOW), request_id)

    assert sent is True
    assert store.list_requests() == ()
    account = store.account_by_email("ada@example.com")
    assert account is not None
    assert account.password_hash == ""
    assert account.language == "fr"
    assert "invitation" in mailer.sent[0].body.lower() or "mot de passe" in mailer.sent[0].body.lower()


def test_refusing_deletes_the_request_and_sends_nothing() -> None:
    from livingpaper.application.teacher_account import refuse_request

    store = MemoryTeacherStore()
    _mail_service, mailer = _mail()
    request_teacher_account(store, MemoryAdmin(ADMIN), FrozenClock(NOW), "Ada", "ada@example.com", "West", "en")
    request_id = store.list_requests()[0].id
    mailer.sent.clear()

    refuse_request(store, request_id)

    assert store.list_requests() == ()
    assert store.account_by_email("ada@example.com") is None
    assert mailer.sent == []


def test_the_invitation_sets_the_password_once() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    passwords = Argon2Passwords()
    request_teacher_account(store, MemoryAdmin(ADMIN), FrozenClock(NOW), "Ada", "ada@example.com", "West", "en")
    approve_request(store, mail, FrozenClock(NOW), store.list_requests()[0].id)
    token = mailer.sent[-1].body.split("token=")[1].split()[0]

    first = set_password_from_link(store, mail, passwords, FrozenClock(NOW), token, "invitation", "a-teacher-password")
    second = set_password_from_link(store, mail, passwords, FrozenClock(NOW), token, "invitation", "another-password-1")

    assert first == "ok"
    assert second == "used"
    account = store.account_by_email("ada@example.com")
    assert account is not None
    assert passwords.verify(account.password_hash, "a-teacher-password")


def test_opening_the_link_does_not_consume_it() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    request_teacher_account(store, MemoryAdmin(ADMIN), FrozenClock(NOW), "Ada", "ada@example.com", "West", "en")
    approve_request(store, mail, FrozenClock(NOW), store.list_requests()[0].id)
    token = mailer.sent[-1].body.split("token=")[1].split()[0]

    seen = mail.inspect_link(token)

    assert seen.status == "ok"
    assert mail.inspect_link(token).status == "ok"


def test_sign_in_cannot_tell_unknown_wrong_and_disabled_apart() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    passwords = Argon2Passwords()
    clock = FrozenClock(NOW)
    request_teacher_account(store, MemoryAdmin(ADMIN), clock, "Ada", "ada@example.com", "West", "en")
    approve_request(store, mail, clock, store.list_requests()[0].id)
    token = mailer.sent[-1].body.split("token=")[1].split()[0]
    set_password_from_link(store, mail, passwords, clock, token, "invitation", "a-teacher-password")
    teacher_id = store.account_by_email("ada@example.com").id  # type: ignore[union-attr]

    unknown = teacher_sign_in(store, passwords, clock, "nobody@example.com", "a-teacher-password", "1.1.1.1", DUMMY)
    wrong = teacher_sign_in(store, passwords, clock, "ada@example.com", "wrong-password-1", "1.1.1.1", DUMMY)
    disable_teacher(store, teacher_id)
    disabled = teacher_sign_in(store, passwords, clock, "ada@example.com", "a-teacher-password", "1.1.1.1", DUMMY)

    assert unknown.ok is False and wrong.ok is False and disabled.ok is False
    assert unknown.locked is False and wrong.locked is False and disabled.locked is False


def test_disabling_ends_sessions_and_enabling_restores_sign_in() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    passwords = Argon2Passwords()
    clock = FrozenClock(NOW)
    request_teacher_account(store, MemoryAdmin(ADMIN), clock, "Ada", "ada@example.com", "West", "en")
    approve_request(store, mail, clock, store.list_requests()[0].id)
    token = mailer.sent[-1].body.split("token=")[1].split()[0]
    set_password_from_link(store, mail, passwords, clock, token, "invitation", "a-teacher-password")
    signed = teacher_sign_in(store, passwords, clock, "ada@example.com", "a-teacher-password", "1.1.1.1", DUMMY)
    teacher_id = store.account_by_email("ada@example.com").id  # type: ignore[union-attr]

    disable_teacher(store, teacher_id)
    assert teacher_session_is_valid(store, clock, signed.session_id) is None
    enable_teacher(store, teacher_id)
    again = teacher_sign_in(store, passwords, clock, "ada@example.com", "a-teacher-password", "1.1.1.1", DUMMY)

    assert again.ok is True


def test_a_reset_ends_the_other_sessions() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    passwords = Argon2Passwords()
    clock = FrozenClock(NOW)
    request_teacher_account(store, MemoryAdmin(ADMIN), clock, "Ada", "ada@example.com", "West", "en")
    approve_request(store, mail, clock, store.list_requests()[0].id)
    invitation = mailer.sent[-1].body.split("token=")[1].split()[0]
    set_password_from_link(store, mail, passwords, clock, invitation, "invitation", "a-teacher-password")
    first = teacher_sign_in(store, passwords, clock, "ada@example.com", "a-teacher-password", "1.1.1.1", DUMMY)
    teacher_id = store.account_by_email("ada@example.com").id  # type: ignore[union-attr]
    send_reset(store, mail, teacher_id)
    reset_token = mailer.sent[-1].body.split("token=")[1].split()[0]

    status = reset_teacher_password(store, mail, passwords, clock, reset_token, "a-new-teacher-pass")

    assert status == "ok"
    assert teacher_session_is_valid(store, clock, first.session_id) is None


def test_a_session_lasts_thirty_days() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    passwords = Argon2Passwords()
    clock = FrozenClock(NOW)
    request_teacher_account(store, MemoryAdmin(ADMIN), clock, "Ada", "ada@example.com", "West", "en")
    approve_request(store, mail, clock, store.list_requests()[0].id)
    token = mailer.sent[-1].body.split("token=")[1].split()[0]
    set_password_from_link(store, mail, passwords, clock, token, "invitation", "a-teacher-password")
    signed = teacher_sign_in(store, passwords, clock, "ada@example.com", "a-teacher-password", "1.1.1.1", DUMMY)

    clock.set(NOW + timedelta(days=30) - timedelta(seconds=1))
    assert teacher_session_is_valid(store, clock, signed.session_id) is not None
    clock.set(NOW + timedelta(days=30, seconds=1))
    assert teacher_session_is_valid(store, clock, signed.session_id) is None
    _ = hash_session_id


def test_a_disabled_teacher_gets_no_reset_mail() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    passwords = Argon2Passwords()
    clock = FrozenClock(NOW)
    request_teacher_account(store, MemoryAdmin(ADMIN), clock, "Ada", "ada@example.com", "West", "en")
    approve_request(store, mail, clock, store.list_requests()[0].id)
    token = mailer.sent[-1].body.split("token=")[1].split()[0]
    set_password_from_link(store, mail, passwords, clock, token, "invitation", "a-teacher-password")
    teacher_id = store.account_by_email("ada@example.com").id  # type: ignore[union-attr]
    disable_teacher(store, teacher_id)
    mailer.sent.clear()

    sent = send_reset(store, mail, teacher_id)
    asked = send_invitation(store, mail, teacher_id)

    assert sent is False
    assert asked is False
    assert mailer.sent == []


def test_a_second_click_on_approve_is_not_an_error_and_makes_no_second_account() -> None:
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    request_teacher_account(store, MemoryAdmin(ADMIN), FrozenClock(NOW), "Ada", "ada@example.com", "West", "fr")
    request_id = store.list_requests()[0].id

    clicks = [approve_request(store, mail, FrozenClock(NOW), request_id) for _ in range(2)]

    assert clicks == [True, True]
    assert len(store.list_accounts()) == 1 and len(mailer.sent) == 1


def test_a_second_invitation_changes_the_password_and_ends_the_sessions() -> None:
    """The admin may send an invitation to a teacher who already has a password: whoever is signed in must leave."""
    store = MemoryTeacherStore()
    mail, mailer = _mail()
    passwords = Argon2Passwords()
    clock = FrozenClock(NOW)
    request_teacher_account(store, MemoryAdmin(ADMIN), clock, "Ada", "ada@example.com", "West", "en")
    approve_request(store, mail, clock, store.list_requests()[0].id)
    first_link = mailer.sent[-1].body.split("token=")[1].split()[0]
    set_password_from_link(store, mail, passwords, clock, first_link, "invitation", "a-teacher-password")
    session = teacher_sign_in(store, passwords, clock, "ada@example.com", "a-teacher-password", "1.1.1.1", DUMMY)
    send_invitation(store, mail, store.account_by_email("ada@example.com").id)  # type: ignore[union-attr]
    second_link = mailer.sent[-1].body.split("token=")[1].split()[0]

    status = set_password_from_link(store, mail, passwords, clock, second_link, "invitation", "a-new-teacher-pass")

    assert status == "ok"
    assert teacher_session_is_valid(store, clock, session.session_id) is None

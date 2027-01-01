"""Teacher requests, approval, invitation, sign-in, password reset, and disabling an account."""

import logging
import secrets
from dataclasses import dataclass, replace
from datetime import UTC, timedelta
from enum import StrEnum
from typing import Protocol

from livingpaper.application.accounts import AdminAccount, PasswordHasher
from livingpaper.application.admin_account import SIGN_IN_GATE, hash_session_id
from livingpaper.application.clock import Clock
from livingpaper.application.mail import MailError
from livingpaper.application.mail_service import MailService
from livingpaper.application.teachers import TeacherAccount, TeacherRequest, TeacherSession, TeacherStore
from livingpaper.domain.accounts import email_is_valid, normalize_email, password_is_valid
from livingpaper.domain.mail import RESET_PURPOSE
from livingpaper.domain.teachers import SESSION_DAYS, name_is_valid, school_is_valid

logger = logging.getLogger(__name__)
_ADMIN_LANGUAGE = "en"


class AdminLookup(Protocol):
    def get(self) -> AdminAccount | None: ...


class RequestResult(StrEnum):
    ACCEPTED = "accepted"
    INVALID = "invalid"
    LIMITED = "limited"


@dataclass(frozen=True)
class TeacherSignInResult:
    ok: bool
    locked: bool
    session_id: str | None = None
    teacher: TeacherAccount | None = None


@dataclass(frozen=True)
class RequestOutcome:
    result: RequestResult
    created: TeacherRequest | None = None


@dataclass(frozen=True)
class ResetAsk:
    result: RequestResult
    teacher: TeacherAccount | None = None


def request_teacher_account(
    store: TeacherStore,
    admin_store: AdminLookup,
    clock: Clock,
    name: str,
    email: str,
    school: str,
    language: str,
    ip_key: str = "",
) -> RequestOutcome:
    now = clock.now()
    if ip_key and store.is_locked("request-ip", ip_key, now):
        return RequestOutcome(RequestResult.LIMITED)
    if ip_key:
        store.record_failure("request-ip", ip_key, now)
    if not name_is_valid(name) or not school_is_valid(school) or not email_is_valid(email):
        return RequestOutcome(RequestResult.INVALID)
    normalized = normalize_email(email)
    admin = admin_store.get()
    if admin is not None and admin.email == normalized:
        return RequestOutcome(RequestResult.ACCEPTED)
    if store.request_by_email(normalized) is not None or store.account_by_email(normalized) is not None:
        return RequestOutcome(RequestResult.ACCEPTED)
    stored = TeacherRequest(
        id=secrets.token_hex(16),
        name=name.strip(),
        email=normalized,
        school=school.strip(),
        language=language if language in {"en", "fr"} else "en",
        created_at=now,
    )
    store.add_request(stored)
    return RequestOutcome(RequestResult.ACCEPTED, stored)


def notify_admin_of_request(mail: MailService, admin_email: str, created: TeacherRequest) -> None:
    _try_mail(
        lambda: mail.send_new_teacher_request(
            to=admin_email,
            language=_ADMIN_LANGUAGE,
            teacher_name=created.name,
            teacher_email=created.email,
            school=created.school,
        )
    )


def approve_request(store: TeacherStore, mail: MailService, clock: Clock, request_id: str) -> bool:
    """False when the invitation could not be sent. A second click finds the request already answered: nothing is wrong."""
    found = store.get_request(request_id)
    if found is None or not store.delete_request(request_id):
        return True
    if store.account_by_email(found.email) is not None:
        return False
    account = TeacherAccount(
        id=secrets.token_hex(16),
        name=found.name,
        email=found.email,
        school=found.school,
        password_hash="",
        language=found.language,
        disabled=False,
        created_at=clock.now(),
    )
    store.add_account(account)
    return _send_invitation(mail, account)


def refuse_request(store: TeacherStore, request_id: str) -> None:
    store.delete_request(request_id)


def send_invitation(store: TeacherStore, mail: MailService, teacher_id: str) -> bool:
    account = store.get_account(teacher_id)
    if account is None or account.disabled:
        return False
    return _send_invitation(mail, account)


def send_reset(store: TeacherStore, mail: MailService, teacher_id: str) -> bool:
    account = store.get_account(teacher_id)
    if account is None or account.disabled or not account.password_hash:
        return False
    return _try_mail(
        lambda: mail.send_password_reset(to=account.email, name=account.name, language=account.language, person=account.email)
    )


def ask_reset(store: TeacherStore, clock: Clock, email: str, ip_key: str) -> ResetAsk:
    now = clock.now()
    if store.is_locked("forgot-ip", ip_key, now) or (
        email_is_valid(email) and store.is_locked("forgot-email", normalize_email(email), now)
    ):
        return ResetAsk(RequestResult.LIMITED)
    store.record_failure("forgot-ip", ip_key, now)
    if email_is_valid(email):
        store.record_failure("forgot-email", normalize_email(email), now)
    if not email_is_valid(email):
        return ResetAsk(RequestResult.ACCEPTED)
    account = store.account_by_email(email)
    if account is None or account.disabled or not account.password_hash:
        return ResetAsk(RequestResult.ACCEPTED)
    return ResetAsk(RequestResult.ACCEPTED, account)


def notify_reset(mail: MailService, account: TeacherAccount) -> None:
    _try_mail(
        lambda: mail.send_password_reset(to=account.email, name=account.name, language=account.language, person=account.email)
    )


def inspect_password_link(mail: MailService, token: str, purpose: str) -> str:
    seen = mail.inspect_link(token)
    if seen.status != "ok" or seen.purpose != purpose:
        return seen.status if seen.status != "ok" else "unknown"
    return "ok"


def set_password_from_link(
    store: TeacherStore,
    mail: MailService,
    passwords: PasswordHasher,
    clock: Clock,
    token: str,
    purpose: str,
    password: str,
) -> str:
    if not password_is_valid(password):
        return "invalid"
    seen = mail.inspect_link(token)
    if seen.status != "ok" or seen.purpose != purpose or not seen.person:
        return seen.status if seen.status != "ok" else "unknown"
    account = store.account_by_email(seen.person)
    if account is None or account.disabled:
        return "unknown"
    consumed = mail.consume_link(token)
    if consumed.status != "ok":
        return consumed.status
    store.replace_account(replace(account, password_hash=passwords.hash(password)))
    store.delete_sessions_of(account.id)
    return "ok"


def reset_teacher_password(
    store: TeacherStore,
    mail: MailService,
    passwords: PasswordHasher,
    clock: Clock,
    token: str,
    password: str,
) -> str:
    return set_password_from_link(store, mail, passwords, clock, token, RESET_PURPOSE, password)


def teacher_sign_in(
    store: TeacherStore,
    passwords: PasswordHasher,
    clock: Clock,
    email: str,
    password: str,
    ip_key: str,
    dummy_hash: str,
) -> TeacherSignInResult:
    with SIGN_IN_GATE:
        now = clock.now()
        normalized = normalize_email(email)
        # The same counts as the admin, who signs in on the same page: different ones would tell which e-mail is the admin.
        if store.is_locked("email", normalized, now) or store.is_locked("ip", ip_key, now):
            passwords.verify(dummy_hash, password or "x")
            return TeacherSignInResult(False, True)
        account = store.account_by_email(normalized)
        password_ok = False
        if account is not None and account.password_hash and not account.disabled:
            password_ok = passwords.verify(account.password_hash, password)
        else:
            passwords.verify(dummy_hash, password or "x")
        if not password_ok or account is None:
            store.record_failure("email", normalized, now)
            store.record_failure("ip", ip_key, now)
            locked = store.is_locked("email", normalized, now) or store.is_locked("ip", ip_key, now)
            return TeacherSignInResult(False, locked)
        store.clear_failures("email", normalized)
        store.clear_failures("ip", ip_key)
        session_id = secrets.token_urlsafe(32)
        store.create_session(TeacherSession(hash_session_id(session_id), account.id, now + timedelta(days=SESSION_DAYS)))
        return TeacherSignInResult(True, False, session_id, account)


def teacher_sign_out(store: TeacherStore, session_id: str | None) -> None:
    if session_id:
        store.delete_session(hash_session_id(session_id))


def teacher_session_is_valid(store: TeacherStore, clock: Clock, session_id: str | None) -> TeacherAccount | None:
    if not session_id:
        return None
    found = store.get_session(hash_session_id(session_id))
    if found is None:
        return None
    expires = found.expires_at if found.expires_at.tzinfo is not None else found.expires_at.replace(tzinfo=UTC)
    now = clock.now() if clock.now().tzinfo is not None else clock.now().replace(tzinfo=UTC)
    if expires <= now:
        store.delete_session(found.id_hash)
        return None
    account = store.get_account(found.teacher_id)
    if account is None or account.disabled:
        store.delete_sessions_of(found.teacher_id)
        return None
    return account


def disable_teacher(store: TeacherStore, teacher_id: str) -> None:
    account = store.get_account(teacher_id)
    if account is None:
        return
    store.replace_account(replace(account, disabled=True))
    store.delete_sessions_of(teacher_id)


def enable_teacher(store: TeacherStore, teacher_id: str) -> None:
    account = store.get_account(teacher_id)
    if account is None:
        return
    store.replace_account(replace(account, disabled=False))


def start_teacher_session(store: TeacherStore, clock: Clock, account: TeacherAccount) -> str:
    session_id = secrets.token_urlsafe(32)
    store.create_session(TeacherSession(hash_session_id(session_id), account.id, clock.now() + timedelta(days=SESSION_DAYS)))
    return session_id


def _send_invitation(mail: MailService, account: TeacherAccount) -> bool:
    return _try_mail(
        lambda: mail.send_teacher_invitation(to=account.email, name=account.name, language=account.language, person=account.email)
    )


def _try_mail(send: object) -> bool:
    try:
        send()  # type: ignore[operator]
    except MailError:
        logger.info("An e-mail could not be sent.")
        return False
    except Exception:
        logger.info("An e-mail could not be sent.")
        return False
    return True

"""Creating the one admin, resetting the password, signing in and out, and reading a session."""

import hashlib
import secrets
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from livingpaper.application.accounts import AdminAccount, AdminStore, PasswordHasher
from livingpaper.application.clock import Clock
from livingpaper.application.totp import matching_step, new_totp_secret, provisioning_uri
from livingpaper.domain.accounts import (
    LOCK_AFTER,
    LOCK_MINUTES,
    MAX_PASSWORD,
    MIN_PASSWORD,
    RECOVERY_COUNT,
    RECOVERY_LENGTH,
    SESSION_HOURS,
    email_is_valid,
    normalize_email,
    password_is_valid,
)

# Used when the e-mail is unknown, so a missing account takes about as long as a wrong password.
_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# One sign-in (admin or teacher) or password reset at a time: TOTP, recovery codes and the 5-attempt lock are read then written.
SIGN_IN_GATE = threading.Lock()


class AdminAlreadyExistsError(Exception):
    """A second admin e-mail was refused: there is one admin only."""


class AdminAccountError(Exception):
    """The e-mail or the password cannot be used."""


@dataclass(frozen=True)
class CreatedAdmin:
    email: str
    totp_secret: str
    provisioning_uri: str
    recovery_codes: tuple[str, ...]


@dataclass(frozen=True)
class SignInResult:
    ok: bool
    locked: bool
    session_id: str | None = None


def hash_session_id(session_id: str) -> str:
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()


def create_admin(store: AdminStore, passwords: PasswordHasher, email: str, password: str) -> CreatedAdmin:
    if not email_is_valid(email):
        raise AdminAccountError("The e-mail is not valid.")
    if not password_is_valid(password):
        raise AdminAccountError(f"The password must have {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    if store.get() is not None:
        raise AdminAlreadyExistsError("An admin already exists.")
    normalized = normalize_email(email)
    secret = new_totp_secret()
    codes = tuple(_recovery_code() for _ in range(RECOVERY_COUNT))
    store.save_new(
        AdminAccount(
            email=normalized,
            password_hash=passwords.hash(password),
            totp_secret=secret,
            last_totp_step=None,
            recovery_hashes=tuple(passwords.hash(code) for code in codes),
        )
    )
    return CreatedAdmin(normalized, secret, provisioning_uri(secret, normalized), codes)


def reset_admin_password(store: AdminStore, passwords: PasswordHasher, email: str, password: str) -> None:
    if not password_is_valid(password):
        raise AdminAccountError(f"The password must have {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    with SIGN_IN_GATE:
        existing = store.get()
        if existing is None or existing.email != normalize_email(email):
            raise AdminAlreadyExistsError("An admin already exists.")
        store.replace_password(passwords.hash(password))
        store.delete_all_sessions()


def check_password(
    store: AdminStore, passwords: PasswordHasher, clock: Clock, email: str, password: str, ip: str, dummy_hash: str
) -> SignInResult:
    """The first step of the sign-in. ok opens no session: the second factor is still to be given. The failures counted before
    are cleared by the second step only, so guessing codes stays limited."""
    with SIGN_IN_GATE:
        now = clock.now()
        normalized = normalize_email(email)
        locked = _is_locked(store, normalized, ip, now)
        admin = store.get()
        known = admin is not None and admin.email == normalized and not locked
        right = passwords.verify(admin.password_hash if known and admin is not None else dummy_hash, password or "x")
        if locked:
            return SignInResult(False, True)
        if known and right:
            return SignInResult(True, False)
        return _failed(store, normalized, ip, now)


def sign_in(
    store: AdminStore,
    passwords: PasswordHasher,
    clock: Clock,
    email: str,
    password: str,
    code: str,
    recovery: str,
    ip: str,
    dummy_hash: str,
    password_checked: bool = False,
) -> SignInResult:
    """password_checked: the first step (check_password) accepted the password a moment ago."""
    with SIGN_IN_GATE:
        now = clock.now()
        normalized = normalize_email(email)
        if _is_locked(store, normalized, ip, now):
            passwords.verify(dummy_hash, password or "x")
            return SignInResult(False, True)
        admin = store.get()
        password_ok = False
        if admin is not None and admin.email == normalized:
            password_ok = password_checked or passwords.verify(admin.password_hash, password)
        else:
            passwords.verify(dummy_hash, password or "x")
        second_ok = False
        used_step: int | None = None
        used_recovery: str | None = None
        if password_ok and admin is not None:
            recovery_typed = recovery.strip().upper().replace(" ", "")
            if recovery_typed:
                used_recovery = _matching_recovery(passwords, admin.recovery_hashes, recovery_typed)
                second_ok = used_recovery is not None
            else:
                used_step = matching_step(admin.totp_secret, code, now, admin.last_totp_step)
                second_ok = used_step is not None
        if not (password_ok and second_ok):
            return _failed(store, normalized, ip, now)
        store.clear_failures("email", normalized)
        store.clear_failures("ip", ip)
        if used_recovery is not None and not store.consume_recovery(used_recovery):
            return SignInResult(False, False)
        if used_step is not None:
            store.set_last_totp_step(used_step)
        store.delete_all_sessions()
        session_id = secrets.token_urlsafe(32)
        store.create_session(hash_session_id(session_id), now + timedelta(hours=SESSION_HOURS))
        return SignInResult(True, False, session_id)


def _is_locked(store: AdminStore, email: str, ip: str, now: datetime) -> bool:
    return store.is_locked("email", email, now) or store.is_locked("ip", ip, now)


def _failed(store: AdminStore, email: str, ip: str, now: datetime) -> SignInResult:
    store.record_failure("email", email, now)
    store.record_failure("ip", ip, now)
    return SignInResult(False, _is_locked(store, email, ip, now))


def sign_out(store: AdminStore, session_id: str | None) -> None:
    if session_id:
        store.delete_session(hash_session_id(session_id))


def session_is_valid(store: AdminStore, clock: Clock, session_id: str | None) -> bool:
    if not session_id:
        return False
    found = store.get_session(hash_session_id(session_id))
    if found is None:
        return False
    expires = found.expires_at if found.expires_at.tzinfo is not None else found.expires_at.replace(tzinfo=UTC)
    now = clock.now() if clock.now().tzinfo is not None else clock.now().replace(tzinfo=UTC)
    if expires <= now:
        store.delete_session(found.id_hash)
        return False
    return True


def _matching_recovery(passwords: PasswordHasher, hashes: tuple[str, ...], code: str) -> str | None:
    matched: str | None = None
    for hashed in hashes:
        if passwords.verify(hashed, code):
            matched = hashed
    return matched


LOCK_AFTER_FAILURES = LOCK_AFTER
LOCK_WAIT_MINUTES = LOCK_MINUTES


def _recovery_code() -> str:
    return "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(RECOVERY_LENGTH))

"""Creating the one admin of platform mode: Argon2 password, TOTP secret, hashed recovery codes, one e-mail only."""

import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from livingpaper.application.admin_account import (
    AdminAlreadyExistsError,
    create_admin,
    reset_admin_password,
    session_is_valid,
    sign_in,
)
from livingpaper.application.totp import totp_code
from livingpaper.infrastructure.argon2_passwords import Argon2Passwords
from livingpaper.infrastructure.fernet_secret_protector import FernetSecretProtector
from livingpaper.persistence.database import database_url, migrate, open_engine, open_sessions
from livingpaper.persistence.sql_admin_store import SqlAdminStore

ADMIN_EMAIL = "owner@example.com"
ADMIN_PASSWORD = "a-long-password"


class FrozenClock:
    def __init__(self) -> None:
        self._now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now


@pytest.fixture
def store(tmp_path: Path) -> SqlAdminStore:
    engine = open_engine(database_url(None, tmp_path))
    migrate(engine)
    return SqlAdminStore(open_sessions(engine), FernetSecretProtector(tmp_path / "keys"))


def test_create_admin_stores_an_argon2_hash_and_a_totp_secret(store: SqlAdminStore) -> None:
    created = create_admin(store, Argon2Passwords(), "Owner@Example.COM", "a-long-password")

    saved = store.get()
    assert saved is not None
    assert saved.email == "owner@example.com"
    assert saved.password_hash.startswith("$argon2")
    assert "a-long-password" not in saved.password_hash
    assert Argon2Passwords().verify(saved.password_hash, "a-long-password")
    assert created.totp_secret
    assert saved.totp_secret == created.totp_secret
    assert created.provisioning_uri.startswith("otpauth://totp/")
    assert len(created.recovery_codes) >= 4
    assert all(code not in saved.recovery_hashes for code in created.recovery_codes)


def test_a_second_admin_with_another_email_is_refused(store: SqlAdminStore) -> None:
    create_admin(store, Argon2Passwords(), "owner@example.com", "a-long-password")

    with pytest.raises(AdminAlreadyExistsError):
        create_admin(store, Argon2Passwords(), "other@example.com", "another-password")

    saved = store.get()
    assert saved is not None
    assert saved.email == "owner@example.com"


def test_the_same_email_can_reset_the_password(store: SqlAdminStore) -> None:
    first = create_admin(store, Argon2Passwords(), "owner@example.com", "a-long-password")

    reset_admin_password(store, Argon2Passwords(), "owner@example.com", "a-newer-password")

    saved = store.get()
    assert saved is not None
    assert Argon2Passwords().verify(saved.password_hash, "a-newer-password")
    assert not Argon2Passwords().verify(saved.password_hash, "a-long-password")
    assert saved.totp_secret == first.totp_secret


def test_resetting_the_password_ends_every_open_session(store: SqlAdminStore) -> None:
    created = create_admin(store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)
    clock = FrozenClock()
    passwords = Argon2Passwords()
    opened = sign_in(
        store,
        passwords,
        clock,
        ADMIN_EMAIL,
        ADMIN_PASSWORD,
        totp_code(created.totp_secret, clock.now()),
        "",
        "127.0.0.1",
        passwords.hash("not-the-admin-password"),
    )
    assert opened.ok and opened.session_id is not None
    assert session_is_valid(store, clock, opened.session_id)

    reset_admin_password(store, passwords, ADMIN_EMAIL, "a-newer-password")

    assert not session_is_valid(store, clock, opened.session_id)
    assert store.session_hashes() == ()


def test_concurrent_sign_ins_cannot_reuse_one_totp_code(store: SqlAdminStore) -> None:
    created = create_admin(store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)
    clock = FrozenClock()
    passwords = Argon2Passwords()
    dummy = passwords.hash("not-the-admin-password")
    code = totp_code(created.totp_secret, clock.now())
    results: list[bool] = []

    def attempt() -> None:
        outcome = sign_in(store, passwords, clock, ADMIN_EMAIL, ADMIN_PASSWORD, code, "", "127.0.0.1", dummy)
        results.append(outcome.ok)

    workers = [threading.Thread(target=attempt) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert results.count(True) == 1
    assert results.count(False) == 1


def test_concurrent_sign_ins_cannot_reuse_one_recovery_code(store: SqlAdminStore) -> None:
    created = create_admin(store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)
    clock = FrozenClock()
    passwords = Argon2Passwords()
    dummy = passwords.hash("not-the-admin-password")
    recovery = created.recovery_codes[0]
    results: list[bool] = []

    def attempt() -> None:
        outcome = sign_in(store, passwords, clock, ADMIN_EMAIL, ADMIN_PASSWORD, "", recovery, "127.0.0.1", dummy)
        results.append(outcome.ok)

    workers = [threading.Thread(target=attempt) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    assert results.count(True) == 1
    assert results.count(False) == 1


def test_concurrent_wrong_attempts_still_lock_after_five(store: SqlAdminStore) -> None:
    created = create_admin(store, Argon2Passwords(), ADMIN_EMAIL, ADMIN_PASSWORD)
    clock = FrozenClock()
    passwords = Argon2Passwords()
    dummy = passwords.hash("not-the-admin-password")
    code = totp_code(created.totp_secret, clock.now())

    def fail() -> None:
        sign_in(store, passwords, clock, ADMIN_EMAIL, "wrong-password", code, "", "127.0.0.1", dummy)

    workers = [threading.Thread(target=fail) for _ in range(8)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()

    blocked = sign_in(store, passwords, clock, ADMIN_EMAIL, ADMIN_PASSWORD, code, "", "127.0.0.1", dummy)
    assert not blocked.ok
    assert blocked.locked

"""livingpaper create-admin: the one admin of platform mode, never created by a web page."""

import getpass
import sys
from collections.abc import Sequence

import qrcode

from livingpaper.application.admin_account import (
    AdminAccountError,
    AdminAlreadyExistsError,
    create_admin,
    reset_admin_password,
)
from livingpaper.infrastructure.argon2_passwords import Argon2Passwords
from livingpaper.infrastructure.fernet_secret_protector import FernetSecretProtector
from livingpaper.persistence.database import database_url, migrate, open_engine, open_sessions
from livingpaper.persistence.sql_admin_store import SqlAdminStore
from livingpaper.web.config import load_settings


def run_create_admin(arguments: Sequence[str], password: str | None = None) -> None:
    settings = load_settings()
    if settings.mode != "platform":
        print("create-admin is only for platform mode (MODE=platform).", file=sys.stderr)
        raise SystemExit(1)
    email = arguments[0] if arguments else input("Admin e-mail: ").strip()
    secret_password = password if password is not None else _read_password()
    engine = open_engine(database_url(settings.database_url, settings.data_directory))
    try:
        migrate(engine)
        store = SqlAdminStore(open_sessions(engine), FernetSecretProtector(settings.data_directory / "keys"))
        passwords = Argon2Passwords()
        existing = store.get()
        if existing is not None and existing.email != email.strip().lower():
            print("An admin already exists. A second e-mail is refused.", file=sys.stderr)
            raise SystemExit(1)
        if existing is not None:
            try:
                reset_admin_password(store, passwords, email, secret_password)
            except (AdminAccountError, AdminAlreadyExistsError) as error:
                print(str(error), file=sys.stderr)
                raise SystemExit(1) from error
            print(f"The password of {existing.email} was reset.")
            return
        try:
            created = create_admin(store, passwords, email, secret_password)
        except (AdminAccountError, AdminAlreadyExistsError) as error:
            print(str(error), file=sys.stderr)
            raise SystemExit(1) from error
        print(f"The admin {created.email} was created.")
        print("Scan this QR code with an authenticator app, or type the secret. It is shown once.")
        qr = qrcode.QRCode(border=1)
        qr.add_data(created.provisioning_uri)
        qr.make(fit=True)
        qr.print_ascii(invert=True)
        print(created.provisioning_uri)
        print(f"Secret: {created.totp_secret}")
        print("Recovery codes, each used once. Keep them apart from the password:")
        for code in created.recovery_codes:
            print(code)
    finally:
        engine.dispose()


def _read_password() -> str:
    first = getpass.getpass("Password: ")
    second = getpass.getpass("Password again: ")
    if first != second:
        print("The two passwords are not the same.", file=sys.stderr)
        raise SystemExit(1)
    return first

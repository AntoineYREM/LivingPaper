"""Encrypts the API keys with Fernet (AES with an authentication code, from the cryptography package). The text it returns is
URL-safe base64: safe to write in a JSON file.

The encryption key is kept in {data}/keys/settings.fernet.key, made at the first save, so a restart can read the keys again;
deleting it makes the saved keys unreadable (they are then entered again). The .NET version kept its own keys (Data Protection) in
the same folder: the keys it saved cannot be read here and must be entered again.

Be honest about the limit (the README says it): the encryption key sits in the same data volume as settings.json. The encryption
protects a settings.json that leaks alone."""

import os
import threading
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

KEY_FILE_NAME = "settings.fernet.key"


class FernetSecretProtector:
    def __init__(self, keys_directory: Path) -> None:
        self.key_path = keys_directory / KEY_FILE_NAME
        self._fernet: Fernet | None = None
        self._lock = threading.Lock()

    def protect(self, secret: str) -> str:
        fernet = self._key(create=True)
        if fernet is None:
            raise RuntimeError("The encryption key could not be made.")
        return fernet.encrypt(secret.encode("utf-8")).decode("ascii")

    def unprotect(self, protected_text: str) -> str | None:
        if not protected_text or not protected_text.strip():
            return None
        fernet = self._key(create=False)
        if fernet is None:
            return None
        try:
            return fernet.decrypt(protected_text.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError, ValueError):
            # Not protected by this application, altered, or protected with a key that is gone. Never say more.
            return None

    def _key(self, create: bool) -> Fernet | None:
        with self._lock:
            if self._fernet is None:
                existing = self._read_key()
                if existing is not None:
                    self._fernet = existing
                elif create:
                    if self.key_path.is_file():
                        # A damaged key cannot read the keys saved with it: it is set aside, never deleted, and a new one made.
                        self.key_path.replace(self.key_path.with_name(f"{KEY_FILE_NAME}.damaged"))
                    self._fernet = self._make_key()
            return self._fernet

    def _read_key(self) -> Fernet | None:
        if not self.key_path.is_file():
            return None
        try:
            return Fernet(self.key_path.read_bytes().strip())
        except ValueError:
            # Not a key: the keys saved with it are unreadable, and are entered again.
            return None

    def _make_key(self) -> Fernet:
        key = Fernet.generate_key()
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        # Written whole or not at all, and readable by its owner alone from its creation (where the system allows it).
        temporary = self.key_path.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(key)
        temporary.replace(self.key_path)
        return Fernet(key)

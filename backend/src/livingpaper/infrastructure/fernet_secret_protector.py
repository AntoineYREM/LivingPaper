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
                if self.key_path.is_file():
                    self._fernet = Fernet(self.key_path.read_bytes().strip())
                elif create:
                    key = Fernet.generate_key()
                    self.key_path.parent.mkdir(parents=True, exist_ok=True)
                    # Written whole or not at all, readable by its owner alone (where the system allows it).
                    temporary = self.key_path.with_suffix(".tmp")
                    temporary.write_bytes(key)
                    if os.name == "posix":
                        temporary.chmod(0o600)
                    temporary.replace(self.key_path)
                    self._fernet = Fernet(key)
            return self._fernet

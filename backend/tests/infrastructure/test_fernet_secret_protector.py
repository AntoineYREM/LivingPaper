import os
from pathlib import Path

import pytest

from livingpaper.infrastructure.fernet_secret_protector import KEY_FILE_NAME, FernetSecretProtector


def test_a_protected_key_is_not_the_key_and_comes_back_after_a_restart(tmp_path: Path) -> None:
    protected = FernetSecretProtector(tmp_path / "keys").protect("sk-secret")

    assert "sk-secret" not in protected
    assert FernetSecretProtector(tmp_path / "keys").unprotect(protected) == "sk-secret"
    assert (tmp_path / "keys" / KEY_FILE_NAME).is_file()


def test_a_text_altered_protected_elsewhere_or_with_a_lost_key_cannot_be_read(tmp_path: Path) -> None:
    protected = FernetSecretProtector(tmp_path / "a").protect("sk-secret")

    assert FernetSecretProtector(tmp_path / "b").unprotect(protected) is None
    assert FernetSecretProtector(tmp_path / "a").unprotect(protected[:-4] + "AAAA") is None
    # A key saved by the .NET version (ASP.NET Data Protection): it must be entered again.
    assert FernetSecretProtector(tmp_path / "a").unprotect("CfDJ8NotAFernetToken") is None
    assert FernetSecretProtector(tmp_path / "a").unprotect("  ") is None


def test_reading_makes_no_key_file(tmp_path: Path) -> None:
    FernetSecretProtector(tmp_path / "keys").unprotect("anything")

    assert not (tmp_path / "keys").exists()


def test_a_damaged_key_file_makes_the_keys_unreadable_and_is_set_aside_when_a_key_is_saved_again(tmp_path: Path) -> None:
    keys = tmp_path / "keys"
    protected = FernetSecretProtector(keys).protect("sk-old")
    (keys / KEY_FILE_NAME).write_bytes(b"not a key")

    assert FernetSecretProtector(keys).unprotect(protected) is None

    protector = FernetSecretProtector(keys)
    again = protector.protect("sk-new")

    assert protector.unprotect(again) == "sk-new"
    assert (keys / f"{KEY_FILE_NAME}.damaged").read_bytes() == b"not a key"


def test_the_key_file_is_readable_by_its_owner_only_from_the_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    modes: list[int] = []
    real_open = os.open

    def watching_open(path: str, flags: int, mode: int = 0o777) -> int:
        modes.append(mode)
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", watching_open)

    FernetSecretProtector(tmp_path / "keys").protect("sk-secret")

    assert modes and all(mode == 0o600 for mode in modes)

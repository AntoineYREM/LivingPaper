from pathlib import Path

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

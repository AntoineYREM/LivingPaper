"""Without SMTP settings the platform starts and says once that e-mails are off; personal mode needs nothing."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from livingpaper.web.app import create_app
from livingpaper.web.config import Settings


def test_personal_mode_starts_without_smtp_and_says_nothing_about_e_mails(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger="livingpaper"):
        app = create_app(Settings(data_directory=tmp_path / "data", mode="personal"))
        with TestClient(app):
            pass

    assert "e-mail" not in caplog.text.lower()
    assert "email" not in caplog.text.lower()


def test_platform_mode_without_smtp_starts_and_logs_once_that_e_mails_are_off(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger="livingpaper"):
        app = create_app(Settings(data_directory=tmp_path / "data", mode="platform"))
        with TestClient(app):
            pass

    said = [record.getMessage() for record in caplog.records if "e-mail" in record.getMessage().lower()]
    assert len(said) == 1
    assert "off" in said[0].lower()


def test_platform_mode_with_smtp_does_not_say_that_e_mails_are_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("SMTP_USERNAME", "site@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "secret-smtp")
    monkeypatch.setenv("SMTP_FROM", "noreply@books.example")
    monkeypatch.setenv("PUBLIC_URL", "https://books.example")

    with caplog.at_level("INFO", logger="livingpaper"):
        app = create_app(Settings(data_directory=tmp_path / "data", mode="platform"))
        with TestClient(app):
            pass

    assert "e-mails are off" not in caplog.text.lower()
    assert "secret-smtp" not in caplog.text

"""What the application does when it starts."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from livingpaper.persistence.database import DEFAULT_FILE_NAME, current_revision, head_revision
from livingpaper.persistence.prompt_file import PROMPTS_FILE_NAME, FilePromptProvider
from livingpaper.web.app import create_app
from livingpaper.web.config import Settings


def test_the_prompts_file_is_created_in_the_data_folder(tmp_path: Path) -> None:
    app = create_app(Settings(data_directory=tmp_path / "data"))

    assert (tmp_path / "data" / PROMPTS_FILE_NAME).is_file()
    assert isinstance(app.state.prompts, FilePromptProvider)


def test_a_prompts_file_that_cannot_be_used_is_left_untouched_and_the_application_still_starts(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / PROMPTS_FILE_NAME).write_text("{ broken", encoding="utf-8")

    create_app(Settings(data_directory=data))

    assert (data / PROMPTS_FILE_NAME).read_text(encoding="utf-8") == "{ broken"
    assert any(PROMPTS_FILE_NAME in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize(("capture", "level"), [("false", "INFO"), ("true", "WARNING")])
def test_langfuse_turned_on_is_said_in_the_log_with_its_address_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, capture: str, level: str
) -> None:
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://langfuse.local:3000")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-startup-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-startup-test")
    monkeypatch.setenv("LANGFUSE_CAPTURE_CONTENT", capture)

    with caplog.at_level("INFO", logger="livingpaper"):
        app = create_app(Settings(data_directory=tmp_path))
        app.state.tracing.shutdown()

    said = [record for record in caplog.records if "Langfuse" in record.getMessage()]
    assert [record.levelname for record in said] == [level]
    assert "http://langfuse.local:3000" in said[0].getMessage()
    assert "sk-lf" not in caplog.text and "pk-lf" not in caplog.text


def test_langfuse_turned_off_says_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    for name in ("LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_CAPTURE_CONTENT"):
        monkeypatch.delenv(name, raising=False)

    with caplog.at_level("INFO", logger="livingpaper"):
        create_app(Settings(data_directory=tmp_path))

    assert "Langfuse" not in caplog.text


def test_the_start_creates_the_database_and_brings_it_to_the_last_migration(tmp_path: Path) -> None:
    app = create_app(Settings(data_directory=tmp_path / "data"))

    with TestClient(app):
        assert current_revision(app.state.database) == head_revision()

    assert (tmp_path / "data" / DEFAULT_FILE_NAME).is_file()


def test_the_database_comes_from_database_url(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    other = tmp_path / "elsewhere" / "other.db"

    with caplog.at_level("INFO", logger="livingpaper"):
        app = create_app(Settings(data_directory=tmp_path / "data", database_url=f"sqlite:///{other.as_posix()}"))
        with TestClient(app):
            pass

    assert other.is_file()
    assert not (tmp_path / "data" / DEFAULT_FILE_NAME).exists()
    assert "SQLite" in caplog.text


def test_a_wrong_database_url_stops_the_application_with_the_name_of_the_variable(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="DATABASE_URL"):
        create_app(Settings(data_directory=tmp_path, database_url="nothing like an address"))

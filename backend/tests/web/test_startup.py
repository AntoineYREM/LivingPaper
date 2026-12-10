"""What the application does when it starts."""

from pathlib import Path

import pytest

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

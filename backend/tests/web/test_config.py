import re
from pathlib import Path

import pytest

from livingpaper.web.app import create_app
from livingpaper.web.config import REPOSITORY_ROOT, Settings, load_settings
from livingpaper.web.version import app_version


def test_the_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ["DATA_DIRECTORY", "LANGUAGES", "ENVIRONMENT"]:
        monkeypatch.delenv(name, raising=False)

    settings = Settings()

    assert settings.data_directory == Path("data")
    assert settings.languages == ""
    assert settings.environment == "production"
    assert (settings.static_directory / "css" / "tokens.css").is_file()
    assert (settings.translations_directory / "en.json").is_file()


def test_the_settings_come_from_the_environment_variables_of_the_dotnet_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIRECTORY", "/var/livingpaper")
    monkeypatch.setenv("LANGUAGES", "en,fr")
    monkeypatch.setenv("OPENAI_API_KEY", "an unrelated variable is ignored")

    settings = Settings()

    assert settings.data_directory == Path("/var/livingpaper")
    assert settings.languages == "en,fr"


def test_in_development_the_dotenv_file_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text("LANGUAGES=en,fr\nOPENAI_API_KEY=x\n", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    monkeypatch.chdir(tmp_path / "sub")
    monkeypatch.delenv("LANGUAGES", raising=False)

    monkeypatch.setenv("ENVIRONMENT", "development")
    assert load_settings().languages == "en,fr"

    monkeypatch.setenv("ENVIRONMENT", "production")
    assert load_settings().languages == ""


def test_an_unknown_language_stops_the_application(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="LANGUAGES"):
        create_app(Settings(data_directory=tmp_path, languages="zz"))


def test_the_version_is_the_one_of_the_dotnet_version_while_it_is_there() -> None:
    props = REPOSITORY_ROOT / "Directory.Build.props"
    if not props.is_file():
        pytest.skip("the .NET code is gone")
    match = re.search(r"<Version>([^<]+)</Version>", props.read_text(encoding="utf-8"))

    assert match is not None
    assert app_version() == match.group(1)

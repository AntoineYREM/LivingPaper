"""The configuration, from environment variables: the same names as the .NET version (DATA_DIRECTORY, LANGUAGES...)."""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/livingpaper/web/config.py: four folders up is the repository.
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
# While the .NET code is in the repository, both versions share its style sheets, scripts and texts. They move next to the
# Python code when the .NET code is removed (PAPER-128).
DOTNET_WEB = REPOSITORY_ROOT / "src" / "LivingPaper.Web"
DOTNET_PERSISTENCE = REPOSITORY_ROOT / "src" / "LivingPaper.Persistence"


class Settings(BaseSettings):
    # Other variables (OPENAI_API_KEY, LANGFUSE_..., in .env too) are for other parts or tools: ignored here.
    model_config = SettingsConfigDict(extra="ignore")

    # Everything the application stores (prompts, books, settings) lives in this one directory: a Docker volume in production.
    data_directory: Path = Path("data")
    # The languages of the interface besides English ("en,fr" brings French and the language switch back).
    languages: str = ""
    # development reads .env and shows the details of errors.
    environment: Literal["development", "production"] = "production"
    static_directory: Path = DOTNET_WEB / "wwwroot"
    translations_directory: Path = DOTNET_WEB / "Resources"
    # The books already analyzed that the application offers (examples/ in the repository).
    examples_directory: Path = REPOSITORY_ROOT / "examples"
    # The prompts shipped with the application, copied to data/prompts.json at the first start.
    default_prompts_file: Path = DOTNET_PERSISTENCE / "prompts.default.json"


def load_settings() -> Settings:
    """In development only, the variables of .env (found in this or a parent folder) are read too, as Docker Compose does.
    The real environment variables win over the file."""
    if os.environ.get("ENVIRONMENT", "").lower() == "development":
        dotenv = _find_dotenv(Path.cwd())
        if dotenv is not None:
            return Settings(_env_file=dotenv, _env_file_encoding="utf-8")
    return Settings()


def environment_variables() -> Mapping[str, str]:
    """The variables the other options are read from (analysis, chat, Langfuse): the environment, and in development the .env
    file too, as load_settings reads it. The real environment variables win over the file."""
    variables: dict[str, str] = {}
    if os.environ.get("ENVIRONMENT", "").lower() == "development":
        dotenv = _find_dotenv(Path.cwd())
        if dotenv is not None:
            variables.update({name: value for name, value in dotenv_values(dotenv).items() if value is not None})
    variables.update(os.environ)
    return variables


def _find_dotenv(start: Path) -> Path | None:
    for folder in (start, *start.parents):
        candidate = folder / ".env"
        if candidate.is_file():
            return candidate
    return None

"""The configuration, from environment variables: the same names as the .NET version (DATA_DIRECTORY, LANGUAGES...)."""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic_settings import BaseSettings, SettingsConfigDict

WEB = Path(__file__).resolve().parent
PACKAGE = WEB.parent
# backend/src/livingpaper/web/config.py: four folders up is the repository, which holds the examples. In the Docker image the
# package is installed elsewhere, and EXAMPLES_DIRECTORY says where they are.
REPOSITORY_ROOT = WEB.parents[3]


class Settings(BaseSettings):
    # Other variables (OPENAI_API_KEY, LANGFUSE_..., in .env too) are for other parts or tools: ignored here.
    model_config = SettingsConfigDict(extra="ignore")

    # Everything the application stores (prompts, books, settings) lives in this one directory: a Docker volume in production.
    data_directory: Path = Path("data")
    # The database of the accounts, conversations and costs. Empty: a SQLite file of the data directory (livingpaper.db), made by
    # itself. The online site gives its SQL Server: mssql+pymssql://user:password@host:1433/livingpaper.
    database_url: str | None = None
    # The languages of the interface: French and English with the language switch by default; "en" alone hides the switch.
    languages: str = "en,fr"
    # development reads .env and shows the details of errors.
    environment: Literal["development", "production"] = "production"
    # personal (the default): no sign-in. platform: the online site, with the admin created by livingpaper create-admin.
    mode: str = "personal"
    # The style sheets, scripts, fonts and pictures, and the texts of the interface: files of the package.
    static_directory: Path = WEB / "static"
    translations_directory: Path = WEB / "translations"
    # The books already analyzed that the application offers (examples/ in the repository).
    examples_directory: Path = REPOSITORY_ROOT / "examples"
    # The prompts shipped with the application, copied to data/prompts.json at the first start.
    default_prompts_file: Path = PACKAGE / "persistence" / "prompts.default.json"
    # Cloudflare Turnstile, platform mode: both keys, or no check (personal mode, tests, a local platform).
    turnstile_site_key: str | None = None
    turnstile_secret_key: str | None = None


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

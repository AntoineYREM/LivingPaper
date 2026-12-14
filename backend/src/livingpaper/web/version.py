"""The version of the application: the version of pyproject.toml, the single place where it is written."""

from functools import cache
from importlib.metadata import version


@cache
def app_version() -> str:
    return version("livingpaper")

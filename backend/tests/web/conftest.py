from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.web.app import create_app
from livingpaper.web.config import Settings

AppFactory = Callable[..., FastAPI]


@pytest.fixture
def make_app(tmp_path: Path) -> AppFactory:
    """An application with its own temporary data directory; keyword arguments change its settings."""

    def make(**changes: object) -> FastAPI:
        settings = Settings(data_directory=tmp_path / "data", **changes)  # type: ignore[arg-type]
        return create_app(settings)

    return make


@pytest.fixture
def client(make_app: AppFactory) -> Iterator[TestClient]:
    with TestClient(make_app(), follow_redirects=False) as test_client:
        yield test_client

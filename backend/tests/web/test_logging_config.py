"""The configuration of the logs given to uvicorn: the messages of the application are shown, not only those of uvicorn."""

import logging
import logging.config
from collections.abc import Iterator

import pytest

from livingpaper.web.logging_config import LogLevelError, log_config


@pytest.fixture
def restore_logging() -> Iterator[None]:
    logger = logging.getLogger("livingpaper")
    saved = (logger.level, list(logger.handlers), logger.propagate)
    yield
    logger.setLevel(saved[0])
    logger.handlers[:] = saved[1]
    logger.propagate = saved[2]


def test_the_info_messages_of_the_application_reach_a_handler_by_default(restore_logging: None) -> None:
    logging.config.dictConfig(log_config({}))

    logger = logging.getLogger("livingpaper.web.analysis_worker")

    assert logger.isEnabledFor(logging.INFO)
    assert logging.getLogger("livingpaper").handlers


def test_log_level_chooses_the_level(restore_logging: None) -> None:
    logging.config.dictConfig(log_config({"LOG_LEVEL": "warning"}))

    logger = logging.getLogger("livingpaper.web.analysis_worker")

    assert not logger.isEnabledFor(logging.INFO)
    assert logger.isEnabledFor(logging.WARNING)


def test_an_unknown_level_stops_the_start_with_the_name_of_the_variable() -> None:
    with pytest.raises(LogLevelError, match="LOG_LEVEL"):
        log_config({"LOG_LEVEL": "chatty"})


def test_the_configuration_of_uvicorn_is_kept() -> None:
    config = log_config({})

    assert "uvicorn" in config["loggers"] and "uvicorn.access" in config["loggers"]

"""The logs of the application. uvicorn configures only its own loggers: without this, the messages of the application below
WARNING (an analysis that starts or ends, the examples offered) would go nowhere. LOG_LEVEL chooses the level (INFO by default)."""

import copy
from collections.abc import Mapping
from typing import Any

from uvicorn.config import LOGGING_CONFIG

_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class LogLevelError(ValueError):
    pass


def log_config(variables: Mapping[str, str]) -> dict[str, Any]:
    """The configuration of uvicorn, with the loggers of the application written by the same handler, in the same format."""
    level = (variables.get("LOG_LEVEL") or "INFO").strip().upper()
    if level not in _LEVELS:
        raise LogLevelError(f"LOG_LEVEL must be one of {', '.join(_LEVELS)}.")
    config: dict[str, Any] = copy.deepcopy(LOGGING_CONFIG)
    config["loggers"]["livingpaper"] = {"handlers": ["default"], "level": level, "propagate": False}
    return config

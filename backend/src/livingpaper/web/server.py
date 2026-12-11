"""`uv run livingpaper`: starts the application with uvicorn. HOST and PORT choose where it listens (127.0.0.1:8080 by default;
the Docker image listens on 0.0.0.0). LOG_LEVEL chooses what the application logs (INFO by default)."""

import os

import uvicorn

from livingpaper.web.config import environment_variables
from livingpaper.web.logging_config import log_config


def main() -> None:
    development = os.environ.get("ENVIRONMENT", "").lower() == "development"
    uvicorn.run(
        "livingpaper.web.app:create_app",
        factory=True,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8080")),
        reload=development,
        log_config=log_config(environment_variables()),
        # No log of each request: the address can hold the id of a draft in its query string.
        access_log=False,
    )

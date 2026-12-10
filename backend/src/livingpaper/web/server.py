"""`uv run livingpaper`: starts the application with uvicorn. HOST and PORT choose where it listens (127.0.0.1:8080 by default;
the Docker image listens on 0.0.0.0)."""

import os

import uvicorn


def main() -> None:
    development = os.environ.get("ENVIRONMENT", "").lower() == "development"
    uvicorn.run(
        "livingpaper.web.app:create_app",
        factory=True,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8080")),
        reload=development,
        # The address of each request is logged by the application itself, without the query string (it may hold a draft id).
        access_log=False,
    )

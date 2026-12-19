"""`uv run livingpaper` starts the site; `uv run livingpaper create-admin` creates the admin of platform mode."""

import sys

from livingpaper.web.create_admin import run_create_admin
from livingpaper.web.server import main as serve


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "create-admin":
        run_create_admin(sys.argv[2:])
        return
    serve()

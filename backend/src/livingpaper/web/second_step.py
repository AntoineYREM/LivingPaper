"""The proof that the password of the admin was right, kept 5 minutes between the two steps of the sign-in: an encrypted cookie,
which opens nothing by itself. It is tied to the password: changing it ends the step."""

import hashlib
import json
from datetime import timedelta
from typing import Any

from fastapi import FastAPI, Request
from starlette.responses import Response

STEP_COOKIE = "lp_second_step"
STEP_PATH = "/sign-in"
STEP_SECONDS = 300


def start_second_step(request: Request, response: Response) -> None:
    state = request.app.state
    until = state.clock.now() + timedelta(seconds=STEP_SECONDS)
    proof = json.dumps({"until": until.timestamp(), "password": _fingerprint(request.app)})
    response.set_cookie(
        STEP_COOKIE,
        state.secrets.protect(proof),
        max_age=STEP_SECONDS,
        path=STEP_PATH,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


def second_step_is_open(request: Request) -> bool:
    clear = request.app.state.secrets.unprotect(request.cookies.get(STEP_COOKIE) or "")
    if clear is None:
        return False
    try:
        proof: Any = json.loads(clear)
        until, password = float(proof["until"]), str(proof["password"])
    except (ValueError, KeyError, TypeError):
        return False
    return until > request.app.state.clock.now().timestamp() and password == _fingerprint(request.app)


def end_second_step(response: Response) -> None:
    response.delete_cookie(STEP_COOKIE, path=STEP_PATH, httponly=True, samesite="lax")


def _fingerprint(app: FastAPI) -> str:
    admin = app.state.admin_store.get()
    return "" if admin is None else hashlib.sha256(admin.password_hash.encode("utf-8")).hexdigest()

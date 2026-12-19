"""The command livingpaper create-admin, in platform mode only."""

from pathlib import Path

import pytest

from livingpaper.web.create_admin import run_create_admin
from tests.web.conftest import AppFactory
from tests.web.platform_helpers import SESSION_COOKIE, FrozenClock, make_admin, platform_app, sign_in, started


def test_create_admin_is_refused_in_personal_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_DIRECTORY", str(tmp_path / "data"))
    monkeypatch.delenv("MODE", raising=False)

    with pytest.raises(SystemExit) as stopped:
        run_create_admin(["owner@example.com"], password="a-long-password")

    assert stopped.value.code != 0


def test_create_admin_prints_the_totp_secret_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATA_DIRECTORY", str(tmp_path / "data"))
    monkeypatch.setenv("MODE", "platform")

    run_create_admin(["owner@example.com"], password="a-long-password")
    printed = capsys.readouterr().out

    assert "owner@example.com" in printed
    assert "otpauth://totp/" in printed
    with pytest.raises(SystemExit):
        run_create_admin(["other@example.com"], password="another-password")


def test_resetting_the_password_stops_the_old_session_cookie(
    make_app: AppFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = platform_app(make_app)
    client = started(app)
    clock = FrozenClock()
    app.state.clock = clock
    created = make_admin(app)
    try:
        assert sign_in(client, created.totp_secret, clock).status_code == 302
        old = client.cookies[SESSION_COOKIE]
        assert client.get("/settings").status_code == 200

        monkeypatch.setenv("DATA_DIRECTORY", str(tmp_path / "data"))
        monkeypatch.setenv("MODE", "platform")
        run_create_admin(["owner@example.com"], password="a-newer-password")

        client.cookies.clear()
        client.cookies.set(SESSION_COOKIE, old)
        again = client.get("/settings")
        assert again.status_code == 302
        assert again.headers["location"].startswith("/sign-in")
    finally:
        client.__exit__(None, None, None)

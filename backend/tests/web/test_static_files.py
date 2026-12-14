"""The style sheets, scripts, fonts and images (web/static), each with its version in its address (PAPER-115)."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from livingpaper.web.assets import AssetVersions
from tests.web.conftest import AppFactory


def test_a_static_file_is_served_at_the_root_of_the_site(client: TestClient) -> None:
    response = client.get("/css/tokens.css")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")


def test_an_asset_address_carries_the_version_of_its_content(tmp_path: Path) -> None:
    (tmp_path / "js").mkdir()
    script = tmp_path / "js" / "chat.js"
    script.write_text("one", encoding="utf-8")
    first = AssetVersions(tmp_path).url("js/chat.js")

    script.write_text("two", encoding="utf-8")
    second = AssetVersions(tmp_path).url("js/chat.js")

    assert first.startswith("/js/chat.js?v=")
    assert second.startswith("/js/chat.js?v=")
    assert first != second


def test_the_version_is_the_one_aspnet_writes_so_the_address_stays_the_same(tmp_path: Path) -> None:
    # asp-append-version: the SHA-256 of the file in base64url, without padding.
    (tmp_path / "a.css").write_bytes(b"body{}")

    assert AssetVersions(tmp_path).url("a.css") == "/a.css?v=fJgEClQWV1hGkK4qHMO0KotTsVnMYMXTq7_suurGyUo"


def test_a_missing_asset_is_an_error_not_a_broken_page(tmp_path: Path) -> None:
    try:
        AssetVersions(tmp_path).url("js/missing.js")
    except FileNotFoundError as error:
        assert "missing.js" in str(error)
    else:
        raise AssertionError("a missing asset must be an error")


def test_an_asset_outside_the_static_folder_is_refused(tmp_path: Path) -> None:
    (tmp_path / "root").mkdir()
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")

    try:
        AssetVersions(tmp_path / "root").url("../secret.txt")
    except ValueError:
        pass
    else:
        raise AssertionError("an asset outside the folder must be refused")


def test_the_application_uses_the_versions_of_its_static_files(make_app: AppFactory) -> None:
    app = make_app()

    assert app.state.assets.url("css/tokens.css").startswith("/css/tokens.css?v=")


def test_every_script_and_style_sheet_of_the_templates_has_its_version_in_its_address() -> None:
    # A script written by hand (src="/js/x.js") has no ?v=, so a browser keeps an old copy after an update (PAPER-140).
    templates = Path(__file__).parents[2] / "src" / "livingpaper" / "web" / "templates"
    by_hand = re.compile(r"""(?:src|href)\s*=\s*["']/(?:js|css)/""")

    written_by_hand = [
        f"{page.relative_to(templates)}:{number}"
        for page in sorted(templates.rglob("*.html"))
        for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), start=1)
        if by_hand.search(line)
    ]

    assert written_by_hand == [], "use {{ asset('js/x.js') }} for: " + ", ".join(written_by_hand)

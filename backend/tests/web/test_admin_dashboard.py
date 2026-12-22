"""PAPER-165: the dashboard of the admin, its checklist and its short menu; amounts a person can read."""

import re
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.localizer import Localizer
from livingpaper.web.money import money
from tests.mail_fakes import RecordingMailer
from tests.moderation_fakes import UnavailableModerator
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import FrozenClock, sign_in
from tests.web.test_removal import busy_class as busy_class
from tests.web.test_students import clock as clock
from tests.web.test_students import platform as platform

Site = tuple[TestClient, FastAPI, str, RecordingMailer]


@pytest.mark.parametrize(
    ("amount", "english", "french"),
    [
        ("0", "$0.00", "0,00 $"),
        ("0.000184", "less than $0.01", "moins de 0,01 $"),
        ("0.01", "$0.01", "0,01 $"),
        ("1.236", "$1.24", "1,24 $"),
        ("20", "$20.00", "20,00 $"),
    ],
)
def test_an_amount_is_written_for_a_person(make_app: AppFactory, amount: str, english: str, french: str) -> None:
    catalog = TranslationCatalog.load(make_app().state.settings.translations_directory)
    written = [money(Decimal(amount), Localizer(catalog, code)).replace("\u00a0", " ") for code in ("en", "fr")]

    assert written == [english, french]


def test_a_new_site_shows_what_is_left_to_do(platform: Site, clock: FrozenClock) -> None:
    client, app, secret, _ = platform
    answer = sign_in(client, secret, clock)
    before = client.get("/admin").text
    app.state.moderator = UnavailableModerator()
    page = client.get("/admin").text

    assert answer.headers["location"] == "/admin"
    assert page.count("To do") == before.count("To do") + 1
    assert "without its key, nobody can chat" in page and "without its key, nobody can chat" not in before
    links = re.findall(r'<li><a href="([^"]+)"', page[: page.index("</nav>")])
    assert links == ["/admin", "/", "/examples", "/settings"]


def test_a_site_at_work_shows_what_waits(busy_class: tuple[Site, str], clock: FrozenClock) -> None:
    (client, app, secret, _), _class_id = busy_class
    clock.advance(minutes=1)
    sign_in(client, secret, clock)
    before = client.get("/admin").text
    app.state.alerts.handled_by_admin(app.state.alerts.list_newest()[0].id)
    after = client.get("/admin").text

    assert "1 new alert" in text_of(before) and "BLOCK-ME" not in before
    assert "new alert" not in text_of(after)
    assert "of $20.00" in text_of(after)

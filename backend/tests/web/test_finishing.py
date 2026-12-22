"""PAPER-167: readable dates and amounts, slips to print, the conversations a page at a time."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.application.conversations import PAGE_SIZE, StoredConversation, StoredMessage
from livingpaper.domain.costs import CostLine, paris_day
from livingpaper.web.dates import paris_text
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.localization.localizer import Localizer
from tests.mail_fakes import RecordingMailer
from tests.web.conftest import AppFactory
from tests.web.pages_helpers import text_of
from tests.web.platform_helpers import FrozenClock, sign_in
from tests.web.teacher_helpers import teacher_sign_in
from tests.web.test_students import _class_ready, _join
from tests.web.test_students import clock as clock
from tests.web.test_students import platform as platform

Site = tuple[TestClient, FastAPI, str, RecordingMailer]


@pytest.mark.parametrize(
    ("moment", "english", "french"),
    [
        (datetime(2026, 12, 22, 12, 5, tzinfo=UTC), "22 December 2026, 13:05", "22 d\u00e9cembre 2026, 13:05"),
        # After midnight in Paris, and stored without its zone.
        (datetime(2026, 7, 31, 22, 30), "1 August 2026, 00:30", "1er ao\u00fbt 2026, 00:30"),
    ],
)
def test_a_date_is_written_as_in_the_language(make_app: AppFactory, moment: datetime, english: str, french: str) -> None:
    catalog = TranslationCatalog.load(make_app().state.settings.translations_directory)

    assert [paris_text(moment, Localizer(catalog, code)) for code in ("en", "fr")] == [english, french]


def test_the_admin_reads_the_conversations_a_page_at_a_time(platform: Site, clock: FrozenClock) -> None:
    client, app, secret, _ = platform
    for index in range(PAGE_SIZE + 1):
        at = clock.now() + timedelta(minutes=index)
        said = (StoredMessage("user", "A private sentence", at),)
        talk = StoredConversation(f"{index:032x}", "v", "alice", 1, f"Person {index}.", "Alice", at, at, said)
        app.state.conversations.store.save(talk)
    sign_in(client, secret, clock)
    first = client.get("/admin/conversations").text
    second = client.get("/admin/conversations?page=2").text
    odd = [client.get(f"/admin/conversations?page={page}") for page in ("0", "-1", "x", "9" * 30, "999999")]

    assert first.count("contents__title") == PAGE_SIZE and "Person 50." in first and "Person 0." not in first
    assert "page=2" in first and "page=0" not in first
    assert second.count("contents__title") == 1 and "Person 0." in second and "page=1" in second and "page=3" not in second
    assert "A private sentence" not in first
    assert {answer.status_code for answer in odd} == {200}


def test_the_spending_is_written_for_a_person(platform: Site, clock: FrozenClock) -> None:
    client, app, secret, _ = platform
    now = clock.now()
    for visitor, cost, age in (("small", "0.000184", 0), ("big", "0.4", 1), ("gone", "5", 40)):
        at = now - timedelta(days=age)
        app.state.cost_store.add_line(CostLine(at, paris_day(at), visitor, "ip", "reply", "m", 1, 0, 1, Decimal(cost)))
    sign_in(client, secret, clock)
    page = text_of(client.get("/admin/spending").text)

    assert "less than $0.01 on 15 June 2026" in page
    assert "14 June 2026 $0.40" in page
    assert page.index("big") < page.index("small") and "gone" not in page
    assert "0.000184" not in page and "USD" not in page.replace("(USD)", "")


def test_the_printed_list_is_one_slip_for_each_student(platform: Site, clock: FrozenClock) -> None:
    client, app, secret, mailer = platform
    class_id, code, _ = _class_ready(client, app, secret, clock, mailer)
    client.cookies.clear()
    for name in ("Julie M.", "Hugo P."):
        _join(client, code, name)
        client.cookies.clear()
    teacher_sign_in(client)
    page = client.get(f"/teacher/classes/{class_id}/print").text
    slips = [text_of(part) for part in page.split('<li class="slip">')[1:]]
    codes = {student.name: student.code for student in app.state.students.of_class(class_id)}

    assert len(slips) == 2
    for name, student_code in codes.items():
        slip = next(item for item in slips if name in item)
        assert "testserver/class" in slip and code in slip and student_code in slip and "4e B" in slip

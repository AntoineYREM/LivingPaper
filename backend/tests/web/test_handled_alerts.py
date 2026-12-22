"""PAPER-163: the admin and the teacher each mark an alert as handled, for themselves."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.mail_fakes import RecordingMailer
from tests.web.platform_helpers import FrozenClock, sign_in
from tests.web.teacher_helpers import post_form, teacher_sign_in
from tests.web.test_removal import busy_class as busy_class
from tests.web.test_students import clock as clock
from tests.web.test_students import platform as platform

Site = tuple[TestClient, FastAPI, str, RecordingMailer]
RED = "alert--error"


def test_a_teacher_handles_an_alert_and_the_admin_still_sees_it(busy_class: tuple[Site, str], clock: FrozenClock) -> None:
    (client, app, secret, _), class_id = busy_class
    alert = app.state.alerts.list_newest()[0]
    talk = app.state.conversations.get(alert.conversation_id)
    page = f"/teacher/classes/{class_id}"
    address = f"{page}/alerts/{alert.id}/handled"
    teacher_sign_in(client)
    before = client.get(page).text
    answer = post_form(client, address, {"back": page}, page=page)
    away = post_form(client, address, {"back": "//evil.example/teacher"}, page=page)
    after = [client.get(path).text for path in ("/teacher", page)]
    conversation = client.get(f"{page}/students/{talk.student_id}/conversations/{talk.id}").text
    client.cookies.clear()
    clock.advance(minutes=1)
    sign_in(client, secret, clock)

    assert RED in before and "BLOCK-ME" in before and "Julie M." in before
    assert answer.headers["location"] == page and away.headers["location"] == "/teacher"
    assert not any(RED in shown for shown in after)
    assert "BLOCK-ME" in conversation and "Handled" in conversation and RED not in conversation
    assert RED in client.get("/admin/alerts").text


def test_the_admin_handles_an_alert_and_the_teacher_still_sees_it(busy_class: tuple[Site, str], clock: FrozenClock) -> None:
    (client, app, secret, _), class_id = busy_class
    alert = app.state.alerts.list_newest()[0]
    clock.advance(minutes=1)
    sign_in(client, secret, clock)
    answer = post_form(client, f"/admin/alerts/{alert.id}/handled", {}, page="/admin/alerts")
    page = client.get("/admin/alerts").text
    missing = post_form(client, "/admin/alerts/unknown/handled", {}, page="/admin/alerts")
    client.cookies.clear()
    teacher_sign_in(client)

    assert answer.status_code == 302 and missing.status_code == 404
    assert RED not in page and "BLOCK-ME" in page
    assert RED in client.get(f"/teacher/classes/{class_id}").text


def test_an_alert_is_handled_only_through_its_own_class_and_reader(busy_class: tuple[Site, str]) -> None:
    (client, app, _, _), class_id = busy_class
    alert = app.state.alerts.list_newest()[0]
    refused = [
        post_form(client, f"/teacher/classes/{class_id}/alerts/{alert.id}/handled", {}, page="/"),
        post_form(client, f"/admin/alerts/{alert.id}/handled", {}, page="/"),
    ]
    teacher_sign_in(client)
    refused.append(post_form(client, f"/teacher/classes/other/alerts/{alert.id}/handled", {}, page="/teacher"))
    refused.append(post_form(client, f"/admin/alerts/{alert.id}/handled", {}, page="/teacher"))
    stored = app.state.alerts.store.get(alert.id)

    assert {answer.status_code for answer in refused} <= {302, 403, 404}
    assert stored.admin_handled_at is None and stored.teacher_handled_at is None

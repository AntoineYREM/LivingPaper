"""Helpers for the tests of teacher accounts: fake mail, a request, an approval, a signed-in teacher."""

from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI
from fastapi.testclient import TestClient

from livingpaper.application.mail_service import MailService
from livingpaper.persistence.database import open_sessions
from livingpaper.persistence.sql_link_tokens import SqlLinkTokens
from livingpaper.web.config import Settings
from livingpaper.web.csrf import FIELD_NAME
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.mail_texts import CatalogMailTexts
from tests.mail_fakes import RecordingMailer
from tests.web.platform_helpers import token_of

TEACHER_COOKIE = "lp_teacher"
TEACHER_EMAIL = "ada@example.com"
TEACHER_PASSWORD = "a-teacher-password"
TEACHER_NAME = "Ada Lovelace"
TEACHER_SCHOOL = "West School"
PUBLIC_URL = "https://books.example"


class FailingMailer:
    def send(self, mail: object) -> None:
        from livingpaper.application.mail import MailError

        raise MailError("E-mails are off.")


def attach_mail(app: FastAPI, mailer: Any | None = None, public_url: str = PUBLIC_URL) -> RecordingMailer:
    recorder = mailer if isinstance(mailer, RecordingMailer) else RecordingMailer()
    sender = mailer if mailer is not None else recorder
    catalog = TranslationCatalog.load(Settings().translations_directory)
    app.state.mail = MailService(
        sender,
        SqlLinkTokens(open_sessions(app.state.database)),
        CatalogMailTexts(catalog),
        app.state.clock,
        public_url,
    )
    return recorder


def post_form(client: TestClient, path: str, data: dict[str, str], page: str | None = None) -> Any:
    token = token_of(client, page or path)
    payload = {FIELD_NAME: token, **data}
    return client.post(path, data=payload)


def request_account(
    client: TestClient,
    email: str = TEACHER_EMAIL,
    name: str = TEACHER_NAME,
    school: str = TEACHER_SCHOOL,
    extra: dict[str, str] | None = None,
) -> Any:
    data = {"name": name, "email": email, "school": school}
    if extra:
        data.update(extra)
    return post_form(client, "/teacher-request", data)


def teacher_sign_in(
    client: TestClient,
    email: str = TEACHER_EMAIL,
    password: str = TEACHER_PASSWORD,
) -> Any:
    return post_form(client, "/teacher/sign-in", {"email": email, "password": password})


def token_from_mail(body: str) -> str:
    for part in body.split():
        if "token=" in part:
            query = parse_qs(urlparse(part).query)
            values = query.get("token")
            if values:
                return values[0]
    raise AssertionError("the e-mail holds no link token")


def request_id_of(app: FastAPI, email: str = TEACHER_EMAIL) -> str:
    found = app.state.teachers.request_by_email(email)
    assert found is not None
    return str(found.id)


def teacher_id_of(app: FastAPI, email: str = TEACHER_EMAIL) -> str:
    found = app.state.teachers.account_by_email(email)
    assert found is not None
    return str(found.id)


def approve(client: TestClient, app: FastAPI, email: str = TEACHER_EMAIL) -> Any:
    request_id = request_id_of(app, email)
    return post_form(client, f"/admin/teacher-requests/{request_id}/approve", {}, page="/admin/teacher-requests")


def set_password_from_invitation(client: TestClient, mailer: RecordingMailer, password: str = TEACHER_PASSWORD) -> Any:
    token = token_from_mail(mailer.sent[-1].body)
    page = client.get(f"/invitation?token={token}")
    assert page.status_code == 200
    return post_form(
        client,
        f"/invitation?token={token}",
        {"password": password, "password_confirm": password},
        page=f"/invitation?token={token}",
    )

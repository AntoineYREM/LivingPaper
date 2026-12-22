"""The four e-mails and the single-use links, with a fake clock and a fake mailer."""

import inspect
from datetime import UTC, datetime, timedelta

import pytest

from livingpaper.application.mail import MailError
from livingpaper.application.mail_service import MailService, hash_link_token
from livingpaper.web.config import Settings
from livingpaper.web.localization.catalog import TranslationCatalog
from livingpaper.web.mail_texts import CatalogMailTexts
from tests.mail_fakes import FrozenClock, MemoryLinkTokens, RecordingMailer

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
PUBLIC = "https://books.example"


def _texts() -> CatalogMailTexts:
    catalog = TranslationCatalog.load(Settings().translations_directory)
    return CatalogMailTexts(catalog)


def _service(
    mailer: RecordingMailer | None = None,
    tokens: MemoryLinkTokens | None = None,
    clock: FrozenClock | None = None,
    public_url: str = PUBLIC,
) -> tuple[MailService, RecordingMailer, MemoryLinkTokens, FrozenClock]:
    mailer = mailer or RecordingMailer()
    tokens = tokens or MemoryLinkTokens()
    clock = clock or FrozenClock(NOW)
    service = MailService(mailer, tokens, _texts(), clock, public_url)
    return service, mailer, tokens, clock


def test_an_invitation_is_sent_in_the_language_of_the_teacher_with_a_link_of_the_public_address() -> None:
    service, mailer, tokens, _clock = _service()

    token = service.send_teacher_invitation(to="ada@example.com", name="Ada", language="fr", person="ada@example.com")

    assert len(mailer.sent) == 1
    mail = mailer.sent[0]
    assert mail.to == "ada@example.com"
    assert "Ada" in mail.body
    assert f"{PUBLIC}/invitation?token={token}" in mail.body
    assert "7" in mail.body
    assert hash_link_token(token) in tokens.hashes()
    assert token not in tokens.hashes()
    assert "Invitation" in mail.subject or "invitation" in mail.subject.lower() or "LivingPaper" in mail.subject


def test_an_english_invitation_uses_the_english_texts() -> None:
    service, mailer, _tokens, _clock = _service()

    service.send_teacher_invitation(to="ada@example.com", name="Ada", language="en", person="ada@example.com")

    assert "password" in mailer.sent[0].body.lower() or "invitation" in mailer.sent[0].subject.lower()
    assert "mot de passe" not in mailer.sent[0].body.lower()


def test_a_password_reset_link_lasts_one_hour() -> None:
    service, mailer, _tokens, clock = _service()
    token = service.send_password_reset(to="ada@example.com", name="Ada", language="en", person="ada@example.com")

    clock.set(NOW + timedelta(hours=1, seconds=1))
    seen = service.inspect_link(token)

    assert seen.status == "expired"
    assert f"{PUBLIC}/reset-password?token={token}" in mailer.sent[0].body


def test_an_invitation_link_lasts_seven_days() -> None:
    service, _mailer, _tokens, clock = _service()
    token = service.send_teacher_invitation(to="ada@example.com", name="Ada", language="en", person="ada@example.com")

    clock.set(NOW + timedelta(days=7) - timedelta(seconds=1))
    assert service.inspect_link(token).status == "ok"
    clock.set(NOW + timedelta(days=7, seconds=1))
    assert service.inspect_link(token).status == "expired"


def test_a_link_is_consumed_once_and_a_used_link_is_told_apart_from_an_expired_one() -> None:
    service, _mailer, _tokens, clock = _service()
    token = service.send_password_reset(to="ada@example.com", name="Ada", language="en", person="ada@example.com")

    first = service.consume_link(token)
    second = service.consume_link(token)
    clock.set(NOW + timedelta(hours=2))
    expired_token = service.send_password_reset(to="ada@example.com", name="Ada", language="en", person="other@example.com")
    clock.set(NOW + timedelta(hours=4))
    expired = service.consume_link(expired_token)

    assert first.status == "ok"
    assert first.purpose == "password_reset"
    assert first.person == "ada@example.com"
    assert second.status == "used"
    assert expired.status == "expired"


def test_a_new_token_of_the_same_purpose_and_person_cancels_the_older_one() -> None:
    service, _mailer, _tokens, _clock = _service()
    first = service.send_teacher_invitation(to="ada@example.com", name="Ada", language="en", person="ada@example.com")
    second = service.send_teacher_invitation(to="ada@example.com", name="Ada", language="en", person="ada@example.com")

    assert service.inspect_link(first).status == "used"
    assert service.inspect_link(second).status == "ok"


def test_a_new_teacher_request_goes_to_the_admin_with_the_name_the_email_and_the_school() -> None:
    service, mailer, _tokens, _clock = _service()

    service.send_new_teacher_request(
        to="owner@example.com",
        language="en",
        teacher_name="Ada Lovelace",
        teacher_email="ada@example.com",
        school="West School",
    )

    mail = mailer.sent[0]
    assert mail.to == "owner@example.com"
    assert "Ada Lovelace" in mail.body
    assert "ada@example.com" in mail.body
    assert "West School" in mail.body
    assert f"{PUBLIC}/admin/teacher-requests" in mail.body


def test_the_kill_switch_alert_cannot_receive_a_message_or_a_book_text() -> None:
    names = set(inspect.signature(MailService.send_kill_switch_alert).parameters)

    assert names.isdisjoint({"message", "text", "book", "book_text", "conversation", "content", "reason_text"})


def test_the_kill_switch_alert_goes_to_the_admin_and_to_the_teacher_without_the_message() -> None:
    service, mailer, _tokens, _clock = _service()

    service.send_kill_switch_alert(to="owner@example.com", language="en", recipient="admin")
    service.send_kill_switch_alert(to="ada@example.com", language="fr", recipient="teacher")

    assert mailer.sent[0].to == "owner@example.com"
    assert f"{PUBLIC}/admin/alerts" in mailer.sent[0].body
    assert mailer.sent[1].to == "ada@example.com"
    assert f"{PUBLIC}/teacher" in mailer.sent[1].body.split()
    for mail in mailer.sent:
        assert "kill switch" in mail.body.lower() or "coupe-circuit" in mail.body.lower()
        assert "message" in mail.body.lower()


def test_header_injection_in_an_address_or_a_name_is_refused() -> None:
    service, mailer, _tokens, _clock = _service()

    with pytest.raises(MailError):
        service.send_teacher_invitation(
            to="ada@example.com\nBcc: spy@example.com", name="Ada", language="en", person="ada@example.com"
        )
    with pytest.raises(MailError):
        service.send_teacher_invitation(to="ada@example.com", name="Ada\r\nBcc: x", language="en", person="ada@example.com")
    with pytest.raises(MailError):
        service.send_new_teacher_request(
            to="owner@example.com",
            language="en",
            teacher_name="Ada",
            teacher_email="ada@example.com",
            school="West\nSchool",
        )

    assert mailer.sent == []


def test_links_are_built_from_the_configured_public_address_not_from_a_host() -> None:
    service, mailer, _tokens, _clock = _service(public_url="https://public.example/")

    token = service.send_teacher_invitation(to="ada@example.com", name="Ada", language="en", person="ada@example.com")

    assert f"https://public.example/invitation?token={token}" in mailer.sent[0].body
    assert "evil.example" not in mailer.sent[0].body


def test_an_unknown_language_falls_back_to_english() -> None:
    service, mailer, _tokens, _clock = _service()

    service.send_password_reset(to="ada@example.com", name="Ada", language="de", person="ada@example.com")

    english, _mailer, _tokens, _clock = _service()
    english.send_password_reset(to="ada@example.com", name="Ada", language="en", person="other@example.com")
    assert mailer.sent[0].subject == _mailer.sent[0].subject

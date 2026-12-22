"""Sending the four e-mails of platform mode, and the single-use links they carry."""

import hashlib
import secrets
from datetime import timedelta
from typing import Literal
from urllib.parse import quote, urlsplit

from livingpaper.application.clock import Clock
from livingpaper.application.mail import ConsumeResult, EmailSender, LinkTokenStore, MailError, MailTexts, OffMailer, OutgoingMail
from livingpaper.domain.accounts import email_is_valid, normalize_email
from livingpaper.domain.mail import INVITATION, INVITATION_DAYS, RESET_HOURS, RESET_PURPOSE, header_is_safe
from livingpaper.domain.template import Template

_KNOWN_LANGUAGES = frozenset({"en", "fr"})


def hash_link_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class MailService:
    def __init__(
        self,
        mailer: EmailSender,
        tokens: LinkTokenStore,
        texts: MailTexts,
        clock: Clock,
        public_url: str,
    ) -> None:
        self._mailer = mailer
        self._tokens = tokens
        self._texts = texts
        self._clock = clock
        self._public_url = public_url.rstrip("/")

    @property
    def is_on(self) -> bool:
        return not isinstance(self._mailer, OffMailer)

    def send_teacher_invitation(self, *, to: str, name: str, language: str, person: str) -> str:
        self._require_address(to)
        self._require_header(name)
        token = self._issue(INVITATION, person, timedelta(days=INVITATION_DAYS))
        link = self._link("/invitation", token)
        self._send(
            to,
            language,
            "mail.invitation.subject",
            "mail.invitation.body",
            {"name": name, "link": link, "days": str(INVITATION_DAYS)},
        )
        return token

    def send_password_reset(self, *, to: str, name: str, language: str, person: str) -> str:
        self._require_address(to)
        self._require_header(name)
        token = self._issue(RESET_PURPOSE, person, timedelta(hours=RESET_HOURS))
        link = self._link("/reset-password", token)
        self._send(
            to,
            language,
            "mail.reset.subject",
            "mail.reset.body",
            {"name": name, "link": link, "hours": str(RESET_HOURS)},
        )
        return token

    def send_new_teacher_request(self, *, to: str, language: str, teacher_name: str, teacher_email: str, school: str) -> None:
        self._require_address(to)
        self._require_address(teacher_email)
        self._require_header(teacher_name)
        self._require_header(school)
        self._send(
            to,
            language,
            "mail.request.subject",
            "mail.request.body",
            {
                "name": teacher_name,
                "email": normalize_email(teacher_email),
                "school": school,
                "link": f"{self._require_public_url()}/admin/teacher-requests",
            },
        )

    def send_kill_switch_alert(self, *, to: str, language: str, recipient: Literal["admin", "teacher"]) -> None:
        """A short alert: the signature cannot take the user's message or any book text."""
        self._require_address(to)
        # The alerts of a teacher are at the top of their classes.
        path = "/admin/alerts" if recipient == "admin" else "/teacher"
        self._send(
            to,
            language,
            "mail.alert.subject",
            "mail.alert.body",
            {"link": f"{self._require_public_url()}{path}"},
        )

    def inspect_link(self, token: str) -> ConsumeResult:
        return self._tokens.inspect(hash_link_token(token), self._clock.now())

    def consume_link(self, token: str) -> ConsumeResult:
        return self._tokens.consume(hash_link_token(token), self._clock.now())

    def _issue(self, purpose: str, person: str, lifetime: timedelta) -> str:
        self._require_header(person)
        token = secrets.token_urlsafe(32)
        self._tokens.replace(purpose, person, hash_link_token(token), self._clock.now() + lifetime)
        return token

    def _send(self, to: str, language: str, subject_key: str, body_key: str, values: dict[str, str]) -> None:
        lang = language if language in _KNOWN_LANGUAGES else "en"
        subject = Template.parse(self._texts.text(lang, subject_key)).render(values)
        body = Template.parse(self._texts.text(lang, body_key)).render(values)
        self._require_header(subject)
        self._mailer.send(OutgoingMail(to=normalize_email(to), subject=subject, body=body))

    def _link(self, path: str, token: str) -> str:
        return f"{self._require_public_url()}{path}?token={quote(token, safe='')}"

    def _require_public_url(self) -> str:
        if not self._public_url:
            raise MailError("PUBLIC_URL is missing: the links of the e-mails cannot be built.")
        parts = urlsplit(self._public_url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise MailError("PUBLIC_URL must be an absolute http or https URL.")
        return self._public_url

    def _require_address(self, address: str) -> None:
        if not header_is_safe(address) or not email_is_valid(address):
            raise MailError("The e-mail address cannot be used.")

    def _require_header(self, value: str) -> None:
        if not header_is_safe(value):
            raise MailError("A name or an address cannot hold a line break.")

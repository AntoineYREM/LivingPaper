"""Sending an e-mail through SMTP (the standard library): Brevo by default, any SMTP server. TLS is required."""

import logging
import smtplib
import ssl
from collections.abc import Mapping
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import parseaddr
from urllib.parse import urlsplit

from livingpaper.application.mail import OutgoingMail
from livingpaper.domain.accounts import email_is_valid
from livingpaper.domain.mail import header_is_safe

logger = logging.getLogger(__name__)

BREVO_HOST = "smtp-relay.brevo.com"
DEFAULT_PORT = 587
DEFAULT_TIMEOUT = 15.0
IMPLICIT_TLS_PORT = 465


@dataclass(frozen=True)
class SmtpOptions:
    host: str
    port: int
    username: str
    password: str = field(repr=False)
    sender: str
    timeout: float
    public_url: str


def read_smtp_options(environment: Mapping[str, str]) -> SmtpOptions | None:
    """None when no SMTP setting is given: the platform starts with e-mails off. A half-filled setting is an error that names
    the variable, never its value."""
    host = (environment.get("SMTP_HOST") or "").strip()
    username = (environment.get("SMTP_USERNAME") or environment.get("SMTP_USER") or "").strip()
    password = environment.get("SMTP_PASSWORD") or ""
    sender = (environment.get("SMTP_FROM") or "").strip()
    public_url = (environment.get("PUBLIC_URL") or "").strip()
    port_text = (environment.get("SMTP_PORT") or "").strip()
    timeout_text = (environment.get("SMTP_TIMEOUT") or "").strip()
    wanted = bool(host or username or password or sender)
    if not wanted:
        return None
    if not username:
        raise ValueError("SMTP_USERNAME is missing: SMTP needs a user name, a password, a sender and PUBLIC_URL.")
    if not password:
        raise ValueError("SMTP_PASSWORD is missing: SMTP needs a user name, a password, a sender and PUBLIC_URL.")
    if not sender:
        raise ValueError("SMTP_FROM is missing: SMTP needs a user name, a password, a sender and PUBLIC_URL.")
    if not public_url:
        raise ValueError("PUBLIC_URL is missing: the links of the e-mails are built from it, never from the Host header.")
    if not header_is_safe(sender) or not email_is_valid(parseaddr(sender)[1] or sender):
        raise ValueError("SMTP_FROM is not a usable e-mail address.")
    if not header_is_safe(username):
        raise ValueError("SMTP_USERNAME cannot hold a line break.")
    public_url = _public_url(public_url)
    port = _port(port_text)
    timeout = _timeout(timeout_text)
    return SmtpOptions(
        host=host or BREVO_HOST,
        port=port,
        username=username,
        password=password,
        sender=sender,
        timeout=timeout,
        public_url=public_url,
    )


class SmtpMailer:
    def __init__(self, options: SmtpOptions, ssl_context: ssl.SSLContext | None = None) -> None:
        self._options = options
        self._ssl = ssl_context or ssl.create_default_context()

    def send(self, mail: OutgoingMail) -> None:
        if not header_is_safe(mail.to) or not header_is_safe(mail.subject) or not email_is_valid(mail.to):
            raise ValueError("The e-mail address cannot be used.")
        message = EmailMessage()
        message["From"] = self._options.sender
        message["To"] = mail.to
        message["Subject"] = mail.subject
        message.set_content(mail.body)
        try:
            self._deliver(message)
        except (OSError, smtplib.SMTPException):
            logger.error("An e-mail could not be sent.")
            raise

    def _deliver(self, message: EmailMessage) -> None:
        options = self._options
        if options.port == IMPLICIT_TLS_PORT:
            with smtplib.SMTP_SSL(options.host, options.port, timeout=options.timeout, context=self._ssl) as smtp:
                smtp.login(options.username, options.password)
                smtp.send_message(message)
            return
        with smtplib.SMTP(options.host, options.port, timeout=options.timeout) as smtp:
            smtp.ehlo()
            smtp.starttls(context=self._ssl)
            smtp.ehlo()
            smtp.login(options.username, options.password)
            smtp.send_message(message)


def _public_url(text: str) -> str:
    try:
        parts = urlsplit(text)
        valid = parts.scheme in {"http", "https"} and bool(parts.hostname) and not parts.username and not parts.password
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("PUBLIC_URL must be an absolute http or https URL.")
    return f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")


def _port(text: str) -> int:
    if not text:
        return DEFAULT_PORT
    try:
        port = int(text)
    except ValueError:
        raise ValueError("SMTP_PORT must be a number.") from None
    if not (1 <= port <= 65535):
        raise ValueError("SMTP_PORT must be a number.")
    return port


def _timeout(text: str) -> float:
    if not text:
        return DEFAULT_TIMEOUT
    try:
        timeout = float(text)
    except ValueError:
        raise ValueError("SMTP_TIMEOUT must be a number of seconds.") from None
    if timeout <= 0:
        raise ValueError("SMTP_TIMEOUT must be a number of seconds.")
    return timeout

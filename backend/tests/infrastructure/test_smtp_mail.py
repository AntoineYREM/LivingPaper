"""The SMTP adapter against a fake server on localhost: TLS, timeout, and no secret or recipient in the logs."""

import logging
import socket
import ssl
import threading
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Address
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from livingpaper.application.mail import OutgoingMail
from livingpaper.infrastructure.smtp_mail import SmtpMailer, SmtpOptions, read_smtp_options


def _certificate(directory: Path) -> tuple[Path, Path, Path]:
    now = datetime.now(UTC)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LivingPaper test CA")])
    ca_certificate = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(IPv4Address("127.0.0.1"))]), False)
        .sign(ca_key, hashes.SHA256())
    )
    ca_file = directory / "ca.crt"
    cert_file = directory / "smtp.crt"
    key_file = directory / "smtp.key"
    ca_file.write_bytes(ca_certificate.public_bytes(serialization.Encoding.PEM))
    cert_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()
        )
    )
    return ca_file, cert_file, key_file


class FakeSmtp:
    def __init__(self, ca_file: Path, cert_file: Path, key_file: Path, *, speak: bool = True) -> None:
        self.ca_file = ca_file
        self.cert_file = cert_file
        self.key_file = key_file
        self.speak = speak
        self.messages: list[bytes] = []
        self.saw_starttls = False
        self._clients: list[socket.socket] = []
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(5)
        self.port = int(self._sock.getsockname()[1])
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        with socket.create_connection(("127.0.0.1", self.port), timeout=1):
            pass
        self._thread.join(timeout=2)
        for client in self._clients:
            client.close()
        self._sock.close()

    def client_context(self) -> ssl.SSLContext:
        context = ssl.create_default_context()
        context.load_verify_locations(cafile=str(self.ca_file))
        return context

    def _serve(self) -> None:
        self._sock.settimeout(0.5)
        while not self._stop.is_set():
            try:
                client, _addr = self._sock.accept()
            except TimeoutError:
                continue
            if self._stop.is_set():
                client.close()
                return
            if not self.speak:
                self._clients.append(client)
                continue
            threading.Thread(target=self._session, args=(client,), daemon=True).start()

    def _session(self, client: socket.socket) -> None:
        try:
            client.sendall(b"220 localhost fake SMTP\r\n")
            buffer = b""
            while True:
                chunk = client.recv(4096)
                if not chunk:
                    return
                buffer += chunk
                while b"\r\n" in buffer:
                    line, buffer = buffer.split(b"\r\n", 1)
                    command = line.decode("utf-8", "replace")
                    upper = command.upper()
                    if upper.startswith("EHLO") or upper.startswith("HELO"):
                        client.sendall(b"250-localhost\r\n250-STARTTLS\r\n250-AUTH PLAIN LOGIN\r\n250 OK\r\n")
                    elif upper.startswith("STARTTLS"):
                        self.saw_starttls = True
                        client.sendall(b"220 Ready to start TLS\r\n")
                        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                        context.minimum_version = ssl.TLSVersion.TLSv1_2
                        context.load_cert_chain(str(self.cert_file), str(self.key_file))
                        client = context.wrap_socket(client, server_side=True)
                    elif upper.startswith("AUTH"):
                        client.sendall(b"235 Authentication successful\r\n")
                    elif upper.startswith("MAIL FROM") or upper.startswith("RCPT TO"):
                        client.sendall(b"250 OK\r\n")
                    elif upper.startswith("DATA"):
                        client.sendall(b"354 End data with <CR><LF>.<CR><LF>\r\n")
                        data = buffer
                        buffer = b""
                        while b"\r\n.\r\n" not in data:
                            more = client.recv(4096)
                            if not more:
                                return
                            data += more
                        payload, buffer = data.split(b"\r\n.\r\n", 1)
                        self.messages.append(payload)
                        client.sendall(b"250 OK\r\n")
                    elif upper.startswith("QUIT"):
                        client.sendall(b"221 Bye\r\n")
                        return
                    else:
                        client.sendall(b"250 OK\r\n")
        except OSError:
            return
        finally:
            client.close()


def test_without_smtp_settings_there_are_no_options() -> None:
    assert read_smtp_options({}) is None
    assert read_smtp_options({"SMTP_HOST": "  "}) is None


def test_brevo_is_the_default_host_when_the_other_smtp_settings_are_given() -> None:
    options = read_smtp_options(
        {
            "SMTP_USERNAME": "site@example.com",
            "SMTP_PASSWORD": "secret-smtp",
            "SMTP_FROM": "noreply@books.example",
            "PUBLIC_URL": "https://books.example",
        }
    )

    assert options is not None
    assert options.host == "smtp-relay.brevo.com"
    assert options.port == 587
    assert options.public_url == "https://books.example"


def test_incomplete_smtp_settings_are_refused_with_the_name_of_the_variable() -> None:
    with pytest.raises(ValueError, match="SMTP_PASSWORD"):
        read_smtp_options({"SMTP_USERNAME": "site@example.com", "SMTP_FROM": "noreply@books.example", "PUBLIC_URL": "https://x"})


def test_a_public_url_is_required_when_smtp_is_on() -> None:
    with pytest.raises(ValueError, match="PUBLIC_URL"):
        read_smtp_options(
            {
                "SMTP_USERNAME": "site@example.com",
                "SMTP_PASSWORD": "secret-smtp",
                "SMTP_FROM": "noreply@books.example",
            }
        )


def test_the_adapter_sends_through_the_fake_server_with_tls(tmp_path: Path) -> None:
    ca_file, cert_file, key_file = _certificate(tmp_path)
    server = FakeSmtp(ca_file, cert_file, key_file)
    try:
        mailer = SmtpMailer(
            SmtpOptions(
                host="127.0.0.1",
                port=server.port,
                username="site@example.com",
                password="secret-smtp",
                sender="noreply@books.example",
                timeout=5,
                public_url="https://books.example",
            ),
            ssl_context=server.client_context(),
        )
        mailer.send(OutgoingMail(to="ada@example.com", subject="Hello", body="A short invitation."))
    finally:
        server.close()

    assert server.saw_starttls
    assert server.messages
    payload = server.messages[0].decode("utf-8", "replace")
    assert "Hello" in payload
    assert "A short invitation." in payload


def test_a_timeout_stops_a_server_that_never_answers(tmp_path: Path) -> None:
    ca_file, cert_file, key_file = _certificate(tmp_path)
    server = FakeSmtp(ca_file, cert_file, key_file, speak=False)
    mailer = SmtpMailer(
        SmtpOptions(
            host="127.0.0.1",
            port=server.port,
            username="site@example.com",
            password="secret-smtp",
            sender="noreply@books.example",
            timeout=0.3,
            public_url="https://books.example",
        ),
        ssl_context=server.client_context(),
    )
    try:
        with pytest.raises(OSError):
            mailer.send(OutgoingMail(to="ada@example.com", subject="Hello", body="Body"))
    finally:
        server.close()


def test_logs_never_hold_the_password_or_the_recipient(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    ca_file, cert_file, key_file = _certificate(tmp_path)
    server = FakeSmtp(ca_file, cert_file, key_file)
    mailer = SmtpMailer(
        SmtpOptions(
            host="127.0.0.1",
            port=server.port,
            username="site@example.com",
            password="secret-smtp-password",
            sender="noreply@books.example",
            timeout=5,
            public_url="https://books.example",
        ),
        ssl_context=server.client_context(),
    )
    try:
        with caplog.at_level(logging.DEBUG):
            mailer.send(OutgoingMail(to="hidden-recipient@example.com", subject="Hello", body="Body"))
            broken = SmtpMailer(
                SmtpOptions(
                    host="127.0.0.1",
                    port=1,
                    username="site@example.com",
                    password="secret-smtp-password",
                    sender="noreply@books.example",
                    timeout=0.3,
                    public_url="https://books.example",
                )
            )
            with pytest.raises(OSError):
                broken.send(OutgoingMail(to="hidden-recipient@example.com", subject="Hello", body="Body"))
    finally:
        server.close()

    assert "secret-smtp-password" not in caplog.text
    assert "hidden-recipient@example.com" not in caplog.text

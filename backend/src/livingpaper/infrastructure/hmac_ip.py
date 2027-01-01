"""HMAC of an IP address with a secret of the server, kept in data/keys so a restart hashes the same way."""

import hashlib
import hmac
import ipaddress
import os
import threading
from pathlib import Path

KEY_FILE_NAME = "ip.hmac.key"


def _one_person(ip: str) -> str:
    """The part of an address that stays the same for a person. A home gets a whole IPv6 network (/64) and can change address at
    each request: the network counts, or the limits by address would stop nobody."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if isinstance(address, ipaddress.IPv4Address):
        return str(address)
    if address.ipv4_mapped is not None:
        return str(address.ipv4_mapped)
    return str(ipaddress.IPv6Network((int(address), 64), strict=False))


class HmacIpHasher:
    def __init__(self, keys_directory: Path) -> None:
        self.key_path = keys_directory / KEY_FILE_NAME
        self._key: bytes | None = None
        self._lock = threading.Lock()

    def hash_ip(self, ip: str) -> str:
        return hmac.new(self._secret(), _one_person(ip).encode("utf-8"), hashlib.sha256).hexdigest()

    def _secret(self) -> bytes:
        with self._lock:
            if self._key is None:
                self._key = self._read() or self._make()
            return self._key

    def _read(self) -> bytes | None:
        if not self.key_path.is_file():
            return None
        raw = self.key_path.read_bytes().strip()
        return raw or None

    def _make(self) -> bytes:
        key = os.urandom(32)
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.key_path.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(key)
        temporary.replace(self.key_path)
        return key

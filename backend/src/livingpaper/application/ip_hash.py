"""An IP address stored only as a keyed hash. The address itself is never kept."""

from typing import Protocol


class IpHasher(Protocol):
    def hash_ip(self, ip: str) -> str:
        """HMAC of the address with a secret of the server."""
        ...

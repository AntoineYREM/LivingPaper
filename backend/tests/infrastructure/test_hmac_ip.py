"""The hash of an IP address: one person is one hash, whatever the address their network gives them for each request."""

from pathlib import Path

from livingpaper.infrastructure.hmac_ip import HmacIpHasher


def test_the_addresses_of_one_ipv6_network_give_one_hash(tmp_path: Path) -> None:
    hasher = HmacIpHasher(tmp_path)

    first = hasher.hash_ip("2001:db8:1:2::1")

    assert hasher.hash_ip("2001:db8:1:2:ffff:1234:5678:9abc") == first
    assert hasher.hash_ip("2001:0DB8:0001:0002::1") == first
    assert hasher.hash_ip("2001:db8:1:3::1") != first


def test_an_ipv4_address_stays_itself_even_written_as_ipv6(tmp_path: Path) -> None:
    hasher = HmacIpHasher(tmp_path)

    assert hasher.hash_ip("::ffff:203.0.113.7") == hasher.hash_ip("203.0.113.7")
    assert hasher.hash_ip("203.0.113.8") != hasher.hash_ip("203.0.113.7")


def test_what_is_not_an_address_is_still_hashed(tmp_path: Path) -> None:
    hasher = HmacIpHasher(tmp_path)

    assert hasher.hash_ip("testclient") != hasher.hash_ip("unknown")

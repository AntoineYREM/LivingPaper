"""Header injection and the lifetimes of the e-mail links."""

from livingpaper.domain.mail import INVITATION_DAYS, RESET_HOURS, header_is_safe


def test_a_plain_address_or_name_is_safe() -> None:
    assert header_is_safe("teacher@example.com")
    assert header_is_safe("Ada Lovelace")


def test_a_line_break_in_an_address_or_a_name_is_refused() -> None:
    assert not header_is_safe("teacher@example.com\nBcc: spy@example.com")
    assert not header_is_safe("Ada\r\nLovelace")
    assert not header_is_safe("Ada\x00Lovelace")


def test_the_invitation_lasts_seven_days_and_the_reset_one_hour() -> None:
    assert INVITATION_DAYS == 7
    assert RESET_HOURS == 1

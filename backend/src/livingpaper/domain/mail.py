"""The rules of the e-mails: no line break in a header, and how long a link lasts."""

INVITATION_DAYS = 7
RESET_HOURS = 1
INVITATION = "invitation"
RESET_PURPOSE = "password_reset"


def header_is_safe(value: str) -> bool:
    """False when a value could break an e-mail header (SMTP header injection)."""
    return "\r" not in value and "\n" not in value and "\0" not in value

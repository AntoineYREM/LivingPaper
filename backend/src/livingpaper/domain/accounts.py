"""The rules of the admin account: the e-mail, the password, and how long a session or a lock lasts."""

SESSION_HOURS = 12
LOCK_AFTER = 5
LOCK_MINUTES = 15
MIN_PASSWORD = 12
MAX_PASSWORD = 128
MAX_EMAIL = 254
RECOVERY_COUNT = 8
RECOVERY_LENGTH = 10


def normalize_email(email: str) -> str:
    return email.strip().lower()


def email_is_valid(email: str) -> bool:
    value = normalize_email(email)
    if not (3 <= len(value) <= MAX_EMAIL) or " " in value or value.count("@") != 1:
        return False
    local, domain = value.split("@")
    return bool(local) and "." in domain and not domain.startswith(".") and not domain.endswith(".")


def password_is_valid(password: str) -> bool:
    return MIN_PASSWORD <= len(password) <= MAX_PASSWORD

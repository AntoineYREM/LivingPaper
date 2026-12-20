"""The rules of a teacher account: the lengths of a request, and how long a session lasts."""

from livingpaper.domain.mail import header_is_safe

SESSION_DAYS = 30
MAX_NAME = 100
MAX_SCHOOL = 200
REQUEST_LIMIT = 5
REQUEST_MINUTES = 15


def name_is_valid(name: str) -> bool:
    value = name.strip()
    return 1 <= len(value) <= MAX_NAME and header_is_safe(name)


def school_is_valid(school: str) -> bool:
    value = school.strip()
    return 1 <= len(value) <= MAX_SCHOOL and header_is_safe(school)

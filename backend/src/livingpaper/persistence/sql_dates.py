"""Dates of the database: written as ISO text in UTC, read back with their time zone.

Python 3.12 refuses the datetime adapter of sqlite3. SQL Server refuses more than three decimals in the text of a DATETIME, and
reads the form with a T the same way whatever the language of its login."""

from datetime import UTC, datetime


def aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def store_date(value: datetime) -> str:
    return aware(value).astimezone(UTC).replace(tzinfo=None).isoformat(timespec="milliseconds")


def read_date(value: object) -> datetime:
    if isinstance(value, str):
        return aware(datetime.fromisoformat(value))
    if isinstance(value, datetime):
        return aware(value)
    raise TypeError("A stored date is a datetime or its text.")

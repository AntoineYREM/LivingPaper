from dataclasses import dataclass


@dataclass(frozen=True)
class FieldError:
    """A form field that cannot be accepted. field is the name of the form field ("name", "baseUrl") and code a stable key the
    interface translates. It never holds what the user typed: it could be a key or an address with a password."""

    field: str
    code: str

"""The rules of a class: its name, its code, and the default limits."""

CODE_LENGTH = 6
# Letters and digits without look-alikes: no O/0, no I/1.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MAX_NAME = 100
DEFAULT_CLASSES_PER_TEACHER = 10
DEFAULT_STUDENTS_PER_CLASS = 40


def name_is_valid(name: str) -> bool:
    value = name.strip()
    return 1 <= len(value) <= MAX_NAME


def code_is_valid(code: str) -> bool:
    return len(code) == CODE_LENGTH and all(character in CODE_ALPHABET for character in code)

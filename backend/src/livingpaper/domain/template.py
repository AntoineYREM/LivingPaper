"""A text with {variable} placeholders: the prompts and the texts of the interface."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

# A variable is a name made of letters and digits, starting with a letter, between braces: {bookTitle}. Anything else between
# braces is plain text, so a prompt can show a JSON example ({"characters":[...]}) without escaping.
VARIABLE_PATTERN = re.compile(r"\{([A-Za-z][A-Za-z0-9]*)\}")


@dataclass(frozen=True)
class Template:
    text: str
    # Each variable once, in order of first appearance.
    variable_names: tuple[str, ...]

    @classmethod
    def parse(cls, text: str) -> "Template":
        if not text.strip():
            raise ValueError("A template cannot be empty.")
        names = dict.fromkeys(VARIABLE_PATTERN.findall(text))
        return cls(text, tuple(names))

    def find_unknown_variables(self, allowed: Iterable[str]) -> tuple[str, ...]:
        """The variables used in the template that are not in the allowed list (names are case sensitive)."""
        known = set(allowed)
        return tuple(name for name in self.variable_names if name not in known)

    def render(self, values: Mapping[str, str]) -> str:
        """One pass over the template: a value is inserted as it is and never searched again for placeholders, so a value
        that contains "{profile}" cannot inject another variable. The error names a missing variable, never a value."""

        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in values:
                raise KeyError(f"No value was given for the variable {{{name}}}.")
            return values[name]

        return VARIABLE_PATTERN.sub(replace, self.text)

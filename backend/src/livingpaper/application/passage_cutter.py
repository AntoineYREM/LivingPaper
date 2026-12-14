"""Cuts the parts of a book (see book_splitter.py) into passages of about TARGET_LENGTH characters, never more than PassageLimits.TEXT
(docs/specs/rag.md, section 4; PassageCutter in .NET). A cut falls at the end of a paragraph, else of a sentence, else between two
words, and each passage starts again with the last sentence of the one before. A passage never straddles two parts, and the same text
is always cut the same way.

The text is cut in UTF-16 units, as .NET counts it: a letter beyond the first 65,536 (some Chinese letters, emoji) takes two, held
here as two surrogates while cutting. The passages are then the same as those of the .NET version, and their limits the same."""

from collections.abc import Sequence
from enum import IntEnum

from livingpaper.application.passages import LINE_ENDINGS, Passage, PassageLimits

TARGET_LENGTH = 1500
MAX_LENGTH = PassageLimits.TEXT
# A longer last sentence is not repeated whole: only its last words.
MAX_REPEATED_LENGTH = 200
# A cut is not looked for closer to the start than this: it would leave a passage too short to mean much.
_MIN_LENGTH = TARGET_LENGTH // 2
# How far back the end of a sentence is looked for: a bound, so that a broken text made of thousands of spaces or quotes is still
# cut quickly.
_LOOK_BACK = 100

_CLOSING_MARKS = "»”’)]}」』）】"
_SENTENCE_ENDS = ".!?…"
# These end a sentence even with no space after them (Chinese and Japanese).
_WIDE_SENTENCE_ENDS = "。！？"
# A point after one of these, or after a single capital letter (an initial, "M."), does not end a sentence.
_TITLES = frozenset({"Mr", "Mrs", "Ms", "Dr", "St", "Ste", "Mme", "Mlle", "Mgr", "Prof", "Jr", "Sr"})


class _Boundary(IntEnum):
    """How good a place to cut is, from the worst to the best."""

    NONE = 0
    WORD = 1
    SENTENCE = 2
    PARAGRAPH = 3


def cut_passages(parts: Sequence[str], lines_are_paragraphs: bool) -> list[Passage]:
    """lines_are_paragraphs: False for a PDF, where a line break only marks the end of a page."""
    passages: list[Passage] = []
    repeated = ""
    for part, raw in enumerate(parts):
        text = LINE_ENDINGS.sub("\n", raw)
        if not lines_are_paragraphs:
            text = text.replace("\n", " ")
        text = _to_units(text.strip())
        start = 0
        while start < len(text):
            taken = 0 if not repeated else len(repeated) + 1
            end = _end_of_passage(text, start, TARGET_LENGTH - taken, MAX_LENGTH - taken)
            body = text[start:end].strip()
            if body:
                passages.append(Passage(len(passages) + 1, part, _from_units(repeated), _from_units(body)))
                repeated = _end_of(body)
            start = end
            while start < len(text) and text[start].isspace():
                start += 1
    return passages


def _end_of_passage(text: str, start: int, target: int, maximum: int) -> int:
    """The best kind of place between _MIN_LENGTH and maximum, and of that kind the closest to the target."""
    if len(text) - start <= maximum:
        return len(text)  # What is left fits: a short remainder stays with its passage.
    best = _Boundary.NONE
    cut = start + target
    for end in range(start + _MIN_LENGTH, start + maximum + 1):
        kind = _boundary_at(text, end)
        if kind > best or (kind == best and kind != _Boundary.NONE and abs(end - start - target) < abs(cut - start - target)):
            best, cut = kind, end
    # No place at all (no space for thousands of characters): cut at the target, but not in the middle of a character.
    return cut - 1 if best == _Boundary.NONE and _is_low_surrogate(text[cut]) else cut


def _boundary_at(text: str, at: int) -> _Boundary:
    """What a cut just before text[at] would be."""
    if text[at].isspace() or _closes_at(text, at):
        return _Boundary.NONE  # A passage starts with neither a space nor the closing quote of the sentence before.
    last = at - 1
    floor = max(0, at - _LOOK_BACK)
    spaced = False
    while last >= floor and text[last].isspace():
        if text[last] == "\n":
            return _Boundary.PARAGRAPH
        spaced = True
        last -= 1
    # Back over the closing quotes and brackets, and the space French puts before "»".
    while last >= floor and (text[last].isspace() or text[last] in _CLOSING_MARKS or text[last] in "\"'"):
        last -= 1
    if last < floor:
        return _Boundary.WORD if spaced else _Boundary.NONE
    if text[last] in _WIDE_SENTENCE_ENDS:
        return _Boundary.SENTENCE
    if not spaced:
        return _Boundary.NONE
    # "Why? she said" goes on: a small letter does not start a sentence.
    if text[last] in _SENTENCE_ENDS and not text[at].islower() and not (text[last] == "." and _follows_a_title(text, last)):
        return _Boundary.SENTENCE
    return _Boundary.WORD


def _closes_at(text: str, at: int) -> bool:
    """A straight quote closes only when nothing is stuck to its right."""
    return text[at] in _CLOSING_MARKS or (text[at] in "\"'" and (at + 1 == len(text) or text[at + 1].isspace()))


def _follows_a_title(text: str, point: int) -> bool:
    start = point
    while start > 0 and text[start - 1].isalpha():
        start -= 1
    word = text[start:point]
    return (len(word) == 1 and word.isupper()) or word in _TITLES


def _end_of(body: str) -> str:
    """What the next passage repeats: the last sentence of this one, or its last words when the sentence is too long."""
    earliest = max(0, len(body) - MAX_REPEATED_LENGTH)
    for at in range(len(body) - 1, max(1, earliest) - 1, -1):
        if _boundary_at(body, at) >= _Boundary.SENTENCE:
            return body[at:]
    if earliest == 0:
        return body
    for at in range(earliest, len(body)):
        if body[at - 1].isspace() and not body[at].isspace():
            return body[at:]
    # A very long word: its last characters.
    return body[earliest + 1 if _is_low_surrogate(body[earliest]) else earliest :]


def _is_low_surrogate(unit: str) -> bool:
    return "\udc00" <= unit <= "\udfff"


def _to_units(text: str) -> str:
    """The text as .NET holds it: a letter past U+FFFF becomes its two surrogates."""
    if all(letter < "\U00010000" for letter in text):
        return text
    return "".join(
        letter
        if letter < "\U00010000"
        else chr(0xD800 + ((ord(letter) - 0x10000) >> 10)) + chr(0xDC00 + ((ord(letter) - 0x10000) & 0x3FF))
        for letter in text
    )


def _from_units(text: str) -> str:
    """Back to letters: the surrogates of a letter become the letter again (a cut never separates them)."""
    if all(not "\ud800" <= unit <= "\udfff" for unit in text):
        return text
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le")

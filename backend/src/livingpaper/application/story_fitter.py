"""Makes a story, or a summary of the plot, fit the limit of the book file without losing its end (StoryFitter in .NET): cutting it
at the limit would drop how the book ends (PAPER-64). The longest paragraphs (the scenes) are shortened first, between two
sentences, and keep who is present; the short ones stay whole, and the last one keeps its end."""

from dataclasses import dataclass

from livingpaper.domain.limits import text_length

# A longer paragraph (a model that writes no scenes apart) is handled as several.
_LONGEST_BLOCK = 1500
# Below this, a scene says nothing: there are too many to keep them all.
_SMALLEST_CAP = 60
_PRESENT = "Present:"
# The room kept for what happens, next to who is present: without it the list is dropped.
_SMALLEST_TELLING = 40
_GAP = " … "
_SENTENCE_ENDS = ".!?;"


@dataclass(frozen=True)
class _Block:
    """A paragraph, or a piece of a long one, with what stands before it."""

    before: str
    text: str


def fit_story(text: str, maximum: int) -> str:
    """The limits of the book file count UTF-16 units, as .NET does; the cutting counts letters. A text with letters beyond
    them (an emoji) is cut again a little shorter until it fits."""
    if maximum <= 0:
        raise ValueError("The limit must be positive.")
    limit = maximum
    fitted = _fit(text, limit)
    while text_length(fitted) > maximum and limit > 1:
        limit -= max(1, text_length(fitted) - maximum)
        fitted = _fit(text, max(1, limit))
    return fitted


def _fit(text: str, maximum: int) -> str:
    if len(text) <= maximum:
        return text
    trimmed = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    blocks = _blocks(trimmed)

    # The last block may take a quarter of the room even when the others are cut shorter: it tells the end.
    def last_budget(cap: int) -> int:
        return min(len(blocks[-1].text), max(cap, maximum // 4))

    def total(cap: int) -> int:
        return (
            sum(len(block.before) for block in blocks)
            + sum(min(len(block.text), cap) for block in blocks[:-1])
            + last_budget(cap)
        )

    if not blocks or total(_SMALLEST_CAP) > maximum:
        return _ends(trimmed, maximum)
    # The longest paragraph size that fits.
    low, high = _SMALLEST_CAP, maximum
    while low < high:
        middle = low + (high - low + 1) // 2
        low, high = (middle, high) if total(middle) <= maximum else (low, middle - 1)
    told = "".join(block.before + _start(block.text, low) for block in blocks[:-1])
    return told + blocks[-1].before + _tail(blocks[-1].text, last_budget(low))


def _blocks(text: str) -> list[_Block]:
    blocks: list[_Block] = []
    for line in text.split("\n"):
        before = "" if not blocks else "\n"
        rest = line
        while len(rest) > _LONGEST_BLOCK:
            # After the last sentence that fits, else between two words, else anywhere.
            end = _last_index_of_any(rest, _LONGEST_BLOCK - 1)
            cut = end + 1 if end >= _LONGEST_BLOCK // 2 else rest.rfind(" ", 0, _LONGEST_BLOCK)
            spaced = cut >= _LONGEST_BLOCK // 2
            if not spaced:
                cut = _LONGEST_BLOCK
            blocks.append(_Block(before, rest[:cut].rstrip()))
            before = " " if spaced else ""
            rest = rest[cut:].lstrip()
        blocks.append(_Block(before, rest))
    return blocks


def _start(scene: str, cap: int) -> str:
    """The beginning of a scene, ending on a sentence, followed by who is present."""
    if len(scene) <= cap:
        return scene
    at = scene.rfind(_PRESENT)
    present = scene[at:] if at > 0 and len(scene) - at <= cap - _SMALLEST_TELLING else ""
    told = scene if not present else scene[:at].rstrip()
    room = cap if not present else cap - len(present) - 1
    end = _last_index_of_any(told, min(room, len(told)) - 1)
    if len(told) <= room:
        kept = told
    elif end >= room // 2:
        kept = told[:end] + "."
    else:
        kept = _head(told, room)
    return kept if not present else kept + " " + present


def _head(text: str, length: int) -> str:
    """The first letters, up to the end of a word when there is one not far before."""
    if len(text) <= length:
        return text
    space = text.rfind(" ", 0, length + 1)
    cut = space if space > length // 2 else length
    return text[:cut].rstrip()


def _tail(text: str, length: int) -> str:
    """The last letters, from the start of a sentence or of a word when there is one not far after."""
    if len(text) <= length:
        return text
    start = len(text) - length
    sentence = min((index for index in (text.find(end, start) for end in _SENTENCE_ENDS) if index >= 0), default=-1)
    space = text.find(" ", start)
    if sentence >= 0 and sentence + 2 < len(text) and sentence - start < length // 2 and text[sentence + 1] == " ":
        start = sentence + 2
    elif space >= 0 and space - start < length // 2:
        start = space + 1
    return text[start:].lstrip()


def _ends(text: str, maximum: int) -> str:
    """When the paragraphs cannot all be kept: the beginning and the end."""
    if maximum < 4 * len(_GAP):
        return _tail(text, maximum)
    head = _head(text, (maximum - len(_GAP)) * 2 // 3)
    return head + _GAP + _tail(text, maximum - len(_GAP) - len(head))


def _last_index_of_any(text: str, start: int) -> int:
    """The last sentence end at or before start (LastIndexOfAny in .NET), or -1."""
    if start < 0:
        return -1
    return max(text.rfind(end, 0, start + 1) for end in _SENTENCE_ENDS)

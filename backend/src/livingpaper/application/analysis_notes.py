"""Reads what the model answers during an analysis, and writes what is kept between its steps (AnalysisNotes in .NET). A model often
wraps its JSON in a code fence or a sentence: only what lies between the first "{" and the last "}" is read. A reply of the wrong
shape is refused, never read as "no character": that would hide the error behind an empty result."""

import json
import math
import re
from dataclasses import dataclass
from typing import Any

from livingpaper.application.passages import PassageLimits
from livingpaper.domain.limits import CharacterLimits, clip, text_length

# Each text noted about a character is cut to this many letters, so the notes of a long book stay small.
_NOTE_FIELD_LETTERS = 500
_MARKER = re.compile(r"\s*\[P\d+\]\s*")
# A comma before a closing bracket: JSON refuses it, .NET reads it, and models write it.
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")


@dataclass(frozen=True)
class CharacterNote:
    """What the model noted about one character in one part of the book."""

    name: str
    other_names: list[str]
    role: str
    personality: str
    speech: str
    events: str
    importance: int


@dataclass(frozen=True)
class SceneNote:
    """A moment of the story noted in one part: what happens, and who is there. first_passage and last_passage: the passages of the
    book it covers, both or neither (the passages come with PAPER-123)."""

    summary: str
    present: list[str]
    first_passage: int | None = None
    last_passage: int | None = None


@dataclass(frozen=True)
class PartRead:
    """What the model answered for one part. scenes: None when it gave none, so the story will have a hole there."""

    characters: list[CharacterNote]
    scenes: list[SceneNote] | None


@dataclass(frozen=True)
class PartNotes:
    """The notes of one part as they are kept between the steps. skipped: the model's content filter refused the part even with
    simple notes, so it was left out; that is kept too, so a retry does not ask again."""

    part: int
    skipped: bool
    characters: list[CharacterNote]
    scenes: list[SceneNote] | None = None


@dataclass(frozen=True)
class ChosenCharacter:
    """A character chosen by the merge."""

    name: str
    short_description: str


def try_read_part(reply: str, passages: tuple[int, int] | None = None) -> PartRead | None:
    """The notes of a part: an object with a "characters" array (which may be empty) and, when the model followed the prompt, a
    "scenes" array. passages: the first and last passage numbers of the part when it was sent with numbered passages. None when
    the reply cannot be read."""
    found = _read_characters(reply)
    if found is None:
        return None
    items, scene_items = found
    notes = []
    for item in items:
        name = _text(item, "name", CharacterLimits.NAME)
        if name:
            other_names = [clip(other, CharacterLimits.NAME) for other in _texts(item, "otherNames")]
            notes.append(
                CharacterNote(
                    name,
                    [other for other in other_names if other][:10],
                    _text(item, "role", _NOTE_FIELD_LETTERS),
                    _text(item, "personality", _NOTE_FIELD_LETTERS),
                    _text(item, "speech", _NOTE_FIELD_LETTERS),
                    _text(item, "events", _NOTE_FIELD_LETTERS),
                    _importance(item),
                )
            )
    return PartRead(notes, None if scene_items is None else _read_scenes(scene_items, passages))


def _read_scenes(items: list[dict[str, Any]], passages: tuple[int, int] | None) -> list[SceneNote]:
    def clean(text: str) -> str:
        # A model may copy the markers of the passages into its texts: they mean nothing to a reader.
        return text if passages is None else _MARKER.sub(" ", text).strip()

    scenes = []
    for item in items:
        summary = clean(_text(item, "summary", PassageLimits.SCENE_LETTERS))
        if not summary:
            continue
        present: list[str] = []
        for name in _texts(item, "present"):
            name = clip(clean(name), CharacterLimits.NAME)
            if name and name.lower() not in (kept.lower() for kept in present):
                present.append(name)
        span = _range(item, passages)
        scenes.append(SceneNote(summary, present[: PassageLimits.NAMES_PER_SCENE], *(span if span is not None else (None, None))))
        if len(scenes) == PassageLimits.SCENES_PER_PASSAGE:
            break
    return scenes


def _range(item: dict[str, Any], passages: tuple[int, int] | None) -> tuple[int, int] | None:
    """The passages a scene covers. A number outside the part, a reversed range or a missing end: none."""
    if passages is None:
        return None
    first, last = _passage_number(item, "firstPassage"), _passage_number(item, "lastPassage")
    if first is None or last is None or not (passages[0] <= first <= last <= passages[1]):
        return None
    return first, last


def _passage_number(item: dict[str, Any], name: str) -> int | None:
    """A whole number, also when written as a text, with or without the "P" of the marker ("12", "P12", "[P12]")."""
    value = _property(item, name)
    if isinstance(value, int) and not isinstance(value, bool):
        return value if -(2**31) <= value < 2**31 else None
    if isinstance(value, str):
        digits = value.strip().strip("[]").lstrip("Pp")
        if digits.isascii() and digits.isdigit() and int(digits) < 2**31:
            return int(digits)
    return None


def try_read_merge(reply: str, maximum: int) -> list[ChosenCharacter] | None:
    """The merge: an object with a "characters" array of names and short descriptions. A character with no name or no description
    is dropped; a name that comes twice (whatever its case) is kept once, the first being the most important."""
    found = _read_characters(reply)
    if found is None:
        return None
    chosen: list[ChosenCharacter] = []
    for item in found[0]:
        name = _text(item, "name", CharacterLimits.NAME)
        description = _text(item, "shortDescription", CharacterLimits.SHORT_DESCRIPTION)
        if name and description and all(other.name.lower() != name.lower() for other in chosen):
            chosen.append(ChosenCharacter(name, description))
    return chosen[:maximum]


# ---- What is kept between the steps ----


def part_notes_to_json(notes: PartNotes) -> str:
    return _dumps(_part_notes_json(notes))


def part_notes_from_json(text: str) -> PartNotes:
    data = json.loads(text)
    return PartNotes(
        data["part"],
        data["skipped"],
        [_character_from_json(item) for item in data["characters"]],
        None if data.get("scenes") is None else [_scene_from_json(item) for item in data["scenes"]],
    )


def chosen_to_json(chosen: list[ChosenCharacter]) -> str:
    return _dumps({"characters": [{"name": item.name, "shortDescription": item.short_description} for item in chosen]})


def chosen_from_json(text: str) -> list[ChosenCharacter]:
    return [ChosenCharacter(item["name"], item["shortDescription"]) for item in json.loads(text)["characters"]]


def combine(parts: list[PartNotes], characters_per_part: int, max_letters: int) -> str:
    """The notes of every part as the model receives them in the merge, the profiles and the summary. Past max_letters, each part
    keeps fewer characters (the most important), so a very long book cannot overflow the model's context."""
    text = ""
    for keep in dict.fromkeys(keep for keep in (characters_per_part, 10, 7, 5, 3, 2, 1) if keep <= characters_per_part):
        text = _dumps(
            {
                "parts": [
                    {
                        "part": part.part,
                        "characters": [
                            _character_json(note)
                            for note in sorted(part.characters, key=lambda note: note.importance, reverse=True)[:keep]
                        ],
                    }
                    for part in parts
                ]
            }
        )
        if text_length(text) <= max_letters:
            break
    return text


def combine_scenes(parts: list[PartNotes], max_letters: int) -> str:
    """The scenes of every part as the story step receives them. Past max_letters, each scene is told in fewer letters. A part with
    no scene is left out."""
    text = ""
    for letters in (PassageLimits.SCENE_LETTERS, 1000, 600, 300, 200, 120, 60):
        text = _dumps(
            {
                "parts": [
                    {
                        "part": part.part,
                        "scenes": [{"summary": clip(scene.summary, letters), "present": scene.present} for scene in part.scenes],
                    }
                    for part in parts
                    if part.scenes
                ]
            }
        )
        if text_length(text) <= max_letters:
            break
    return text


def has_scenes(parts: list[PartNotes]) -> bool:
    return any(part.scenes for part in parts)


def has_gaps(parts: list[PartNotes]) -> bool:
    """Some parts gave no scenes: the story then has holes. True too when no part gave any."""
    return any(part.scenes is None for part in parts) or not has_scenes(parts)


# ---- Reading a reply ----


def _read_characters(reply: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]] | None] | None:
    """The characters, and the scenes (None when the reply has no "scenes" array)."""
    first, last = reply.find("{"), reply.rfind("}")
    if first < 0 or last <= first:
        return None
    text = reply[first : last + 1]
    try:
        root = json.loads(text)
    except ValueError:
        try:
            root = json.loads(_TRAILING_COMMA.sub(r"\1", text))
        except ValueError:
            return None
    if not isinstance(root, dict):
        return None
    characters: list[dict[str, Any]] | None = None
    scenes: list[dict[str, Any]] | None = None
    for name, value in root.items():
        if name.lower() == "characters" and isinstance(value, list):
            characters = [item for item in value if isinstance(item, dict)]
        elif name.lower() == "scenes" and isinstance(value, list):
            scenes = [item for item in value if isinstance(item, dict)]
    return None if characters is None else (characters, scenes)


def _property(item: dict[str, Any], name: str) -> Any:
    lowered = name.lower()
    return next((value for key, value in item.items() if key.lower() == lowered), None)


def _text(item: dict[str, Any], name: str, maximum: int) -> str:
    """A text, trimmed and cut on a whole word; anything that is not text is empty."""
    value = _property(item, name)
    return clip(value.strip(), maximum) if isinstance(value, str) else ""


def _texts(item: dict[str, Any], name: str) -> list[str]:
    value = _property(item, name)
    return [element.strip() for element in value if isinstance(element, str)] if isinstance(value, list) else []


def _importance(item: dict[str, Any]) -> int:
    """From 1 to 10; 5 when the model gives none, so a character without a note is neither first nor last."""
    value = _property(item, "importance")
    number = 5.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            number = 5.0
    if not math.isfinite(number):
        number = 5.0 if math.isnan(number) else number
    return int(min(10.0, max(1.0, round(number) if math.isfinite(number) else number)))


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _character_json(note: CharacterNote) -> dict[str, Any]:
    return {
        "name": note.name,
        "otherNames": note.other_names,
        "role": note.role,
        "personality": note.personality,
        "speech": note.speech,
        "events": note.events,
        "importance": note.importance,
    }


def _character_from_json(item: dict[str, Any]) -> CharacterNote:
    return CharacterNote(
        item["name"], item["otherNames"], item["role"], item["personality"], item["speech"], item["events"], item["importance"]
    )


def _scene_from_json(item: dict[str, Any]) -> SceneNote:
    return SceneNote(item["summary"], item["present"], item.get("firstPassage"), item.get("lastPassage"))


def _part_notes_json(notes: PartNotes) -> dict[str, Any]:
    return {
        "part": notes.part,
        "skipped": notes.skipped,
        "characters": [_character_json(note) for note in notes.characters],
        "scenes": None
        if notes.scenes is None
        else [
            {
                "summary": scene.summary,
                "present": scene.present,
                "firstPassage": scene.first_passage,
                "lastPassage": scene.last_passage,
            }
            for scene in notes.scenes
        ],
    }

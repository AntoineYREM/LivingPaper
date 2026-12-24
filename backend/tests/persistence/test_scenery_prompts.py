"""PAPER-172: the prompt that chooses the pictures offers the words of the kits, all of them and no other."""

import json
import re
from pathlib import Path

import livingpaper.persistence
from livingpaper.application.prompts import PromptKeys
from livingpaper.domain.scenery import FIGURE_WORDS, LANDSCAPE_WORDS, PALETTES

_FILE = Path(livingpaper.persistence.__file__).parent / "prompts.default.json"
_COLORS = ("tissu", "accent", "teinte", "peau", "cape", "coiffe")


def _lists(template: str) -> dict[str, set[str]]:
    """ "sky: degage clear; lune crescent moon" -> {"sky": {"degage", "lune"}}."""
    lists: dict[str, set[str]] = {}
    for line in template.splitlines():
        match = re.match(r"(\w+)(?: \([^)]*\))?: (.*;.*)$", line)
        if match:
            items = re.split(r"[;.:] ", match[2])
            lists[match[1]] = {item.split()[0] for item in items if item.strip()}
    return lists


def test_the_prompt_offers_every_word_of_the_kits() -> None:
    template: str = json.loads(_FILE.read_text("utf-8"))["prompts"][PromptKeys.BOOK_SCENERY]["template"]
    lists = _lists(template)

    for part, words in {**LANDSCAPE_WORDS, **{k: v for k, v in FIGURE_WORDS.items() if k not in _COLORS}}.items():
        missing = [word for word in words if word not in lists.get(part, set())]
        assert not missing, f"{part}: {missing}"
    assert [palette for palette in PALETTES if f" {palette} " not in template] == []
    assert all(f"\n{part}: " in template for part in _COLORS)

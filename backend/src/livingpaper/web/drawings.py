"""What a page needs to draw a character: its palette, the words of the kits (js/landscapes.js, js/figures.js) and its first words in
the language of the interface. The drawing itself is made in the browser (js/drawings.js)."""

import json
from dataclasses import dataclass

from livingpaper.domain.book import SOURCE_LANGUAGE, Book, Character
from livingpaper.domain.scenery import CharacterLook, CharacterWords, Landscape, default_scenery

# The panorama of a book is cut in ten slices, one for each character.
SLICES = 10


@dataclass(frozen=True)
class Drawn:
    """A character as the pages show it."""

    name: str
    palette: str
    landscape: str
    figure: str
    scene: str
    place: int
    role: str | None
    opening: tuple[str, ...]
    questions: tuple[str, ...]


def drawn(book: Book, character: Character, language: str) -> Drawn:
    """A book without a scenery, or a character the scenery does not know, gets what the program chooses."""
    positions = [item.position for item in book.characters]
    plain = default_scenery(str(book.id), positions)
    scenery = book.scenery or plain
    look = scenery.looks.get(character.position) or plain.looks[character.position]
    words = look.words.get(language) or look.words.get(SOURCE_LANGUAGE) or CharacterWords()
    own = look.words.get(language)
    return Drawn(
        name=(own.name if own else None) or character.name,
        palette=look.palette,
        landscape=landscape_sheet(scenery.landscape),
        figure=figure_sheet(look),
        scene=look.scene or "",
        place=sorted(positions).index(character.position) % SLICES,
        role=words.role,
        opening=words.opening,
        questions=words.questions,
    )


def landscape_sheet(landscape: Landscape) -> str:
    return _sheet(
        {
            "epoque": landscape.year,
            "imaginaire": landscape.imaginary,
            "ciel": landscape.sky,
            "horizon": landscape.horizon,
            "sujet": landscape.subject,
            "compagnons": list(landscape.companions),
            "premierPlan": landscape.foreground,
            "graine": landscape.seed,
        }
    )


def figure_sheet(look: CharacterLook) -> str:
    return _sheet(dict(look.figure))


def _sheet(words: dict[str, object]) -> str:
    return json.dumps(words, ensure_ascii=False, separators=(",", ":"))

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
    # The language of the role and of the first words.
    language: str


def drawn(book: Book, character: Character, language: str) -> Drawn:
    """A book without a scenery, or a character the scenery does not know, gets what the program chooses."""
    positions = [item.position for item in book.characters]
    plain = default_scenery(str(book.id), positions)
    scenery = book.scenery or plain
    look = scenery.looks.get(character.position) or plain.looks[character.position]
    spoken = language if language in look.words else SOURCE_LANGUAGE
    words = look.words.get(spoken) or CharacterWords()
    return Drawn(
        name=(words.name if spoken == language else None) or character.name,
        palette=look.palette,
        landscape=landscape_sheet(scenery.landscape),
        figure=figure_sheet(look),
        scene=look.scene or "",
        place=sorted(positions).index(character.position) % SLICES,
        role=words.role,
        opening=words.opening,
        questions=words.questions,
        language=spoken,
    )


def cast_of(book: Book, language: str) -> list[Drawn]:
    """The characters of a book, the most important first."""
    return [drawn(book, character, language) for character in sorted(book.characters, key=lambda item: item.position)]


# The pictures of the pages that are not about a book.
_HEADS = {
    "class": (
        Landscape("nuages", "collines", "arbre", ("rond", "maison"), "fleurs"),
        CharacterLook("celadon", {"corps": "enfant", "cheveux": "boucles", "dos": "sac", "objet": "livres", "taille": 0.86}),
    ),
    "library": (
        Landscape("degage", "interieur", "cheminee", (), "parquet"),
        CharacterLook(
            "cobalt",
            {"corps": "fin", "cheveux": "chignon", "poils": "lunettes", "col": "claudine", "bas": "robe", "objet": "livre"},
        ),
    ),
    "examples": (
        Landscape("degage", "collines", "arbre", ("rond", "peuplier"), "herbes"),
        CharacterLook("prairie", {"chapeau": "paille", "cheveux": "court", "garni": "bretelles", "objet": "livres"}),
    ),
    "add": (
        Landscape("nuages", "plaine", "train", ("peuplier",), "barriere"),
        CharacterLook("safran", {"corps": "manteau", "chapeau": "feutre", "col": "revers", "objet": "valise"}),
    ),
    "settings": (
        Landscape("nuages", "ville", "usine", ("maison",), "barriere"),
        CharacterLook("ardoise", {"chapeau": "casquette", "poils": "moustache", "garni": "bretelles", "objet": "outils"}),
    ),
    "teacher": (
        Landscape("degage", "champs", "clocher", ("maison", "rond"), "fleurs"),
        CharacterLook(
            "tilleul", {"cheveux": "raie", "poils": "lunettes", "col": "papillon", "garni": "gilet", "objet": "livres"}
        ),
    ),
    "admin": (
        Landscape("etoiles", "mer", "phare", ("voilier",), "rochers"),
        CharacterLook("nuit", {"corps": "manteau", "chapeau": "casquette", "poils": "barbe", "objet": "lunette"}),
    ),
    "key": (
        Landscape("lune", "toits", "manoir", ("lanterne",), "balustrade"),
        CharacterLook("mauve", {"corps": "fin", "cheveux": "bandeaux", "col": "chale", "bas": "robe", "objet": "cle"}),
    ),
    "privacy": (
        Landscape("nuages", "ville", "temple", ("rond",), "balustrade"),
        CharacterLook("rose", {"corps": "fin", "cheveux": "chignon", "garni": "drape", "bas": "robe", "objet": "balance"}),
    ),
    "error": (
        Landscape("degage", "dunes", "ballon", ("rocher", "palmier"), "rochers"),
        CharacterLook("corail", {"chapeau": "melon", "poils": "moustache", "col": "papillon", "objet": "lanterne"}),
    ),
}


def head_picture(name: str) -> Drawn:
    landscape, look = _HEADS[name]
    return Drawn("", look.palette, landscape_sheet(landscape), figure_sheet(look), "", 0, None, (), (), SOURCE_LANGUAGE)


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

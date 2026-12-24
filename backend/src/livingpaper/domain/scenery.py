"""The scenery of a book: the landscape and the looks its pages are drawn with, and the first words of its characters.

The drawings are made in the browser by two kits (static/js/landscapes.js and figures.js). A scenery only names their pieces: the
words below are those of the kits, in French as in their source, and tests/e2e checks that both lists are the same.

A scenery comes from a model or from an imported file, so nothing in it is trusted: read_scenery keeps the words it knows, cuts the
texts and drops the rest. It never fails on a wrong detail; it answers None when there is no landscape to draw."""

import hashlib
import math
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from livingpaper.domain.limits import CharacterLimits, clip


def _words(text: str) -> tuple[str, ...]:
    return tuple(text.split())


PALETTES = _words("corail brique safran citron tilleul prairie celadon lagune givre cobalt nuit ardoise mauve prune rose braise")
LANDSCAPE_WORDS: Mapping[str, tuple[str, ...]] = {
    "sky": _words("degage lune nuages etoiles oiseaux meteores pluie fumees"),
    "horizon": _words("plaine collines montagnes champs foret mer toits ville dunes falaises interieur"),
    "subject": _words(
        "aucun demeure chateau manoir clocher moulin ferme phare navire tour usine immeubles ruines temple coupoles pagode arbre "
        "champignon pont train ballon cheminee bureau lit table"
    ),
    "companions": _words("peuplier rond sapin nu palmier maison tente lanterne champignon rocher meule voilier immeuble"),
    "foreground": _words("simple herbes bles roseaux haie fleurs vagues balustrade barriere rochers neige parquet"),
}
_INKS = _words("sol pres mil loin toit mur omb lum ble s1 s2 s3 a")
# The parts of a character and the pieces each one can take.
FIGURE_WORDS: Mapping[str, tuple[str, ...]] = {
    "corps": _words(
        "droit fin large rond voute enfant ample soutane manteau uniforme armure anneaux assise quatre ailes insecte tentacules "
        "machine"
    ),
    "tete": _words(
        "humain lapin chat chien loup renard ours lion cochon singe souris loir cheval ane oiseau tortue grenouille poisson "
        "insecte chenille robot martien monstre squelette"
    ),
    "nez": _words("droit court rond busque grand fin plat pointu"),
    "cheveux": _words(
        "aucun court boucles chignon bandeaux longs perruque couronne raie natte noeud queue carre brosse ras crepus fous tonsure"
    ),
    "poils": _words("moustache mouche barbe favoris lunettes longue tombante bouc monocle aucun"),
    "chapeau": _words(
        "feutre large haut coiffe capote toque diademe ruban casquette rond melon canotier paille cloche capeline beret kepi "
        "casque cimier heaume fourrure turban voile cornette fichu capuche laurier fleurs epingles tricorne bicorne nuit fez "
        "globe aucun"
    ),
    "col": _words(
        "aucun fraise rabat haut jabot dentelle claudine romain chale cravate papillon revers officier croise fourrure foulard "
        "marin collier perles gorgerin lange"
    ),
    "dos": _words("aucun cape carapace queue epee capeEpee sac ailes fusil carquois fourrure"),
    "garni": _words(
        "aucun boutons echarpe ceinture gilet tablier anneaux drape brandebourgs medailles bretelles rayures broderie plaques "
        "croix fleuri voyants ventre"
    ),
    "objet": _words(
        "aucun livres lettres bouteille gateau montre tasse fioles pieces eventail etoffe masque champignon lunette rose jouet "
        "bouquet livre journal carte photo cle bougie lanterne pomme pain theiere crane pistolet telephone radio machine globe "
        "balance palette violon luth flute pipe outils epee lance baton canne fourche parapluie ombrelle fusil arc sceptre "
        "baguette valise panier seau cage casque navire chapelet ecran"
    ),
    "bas": _words("auto pantalon culottes bottes robe jupe greves sandales pattes"),
    "tissu": _INKS,
    "accent": _INKS,
    "teinte": _INKS,
    "peau": _INKS,
    "cape": _INKS,
    "coiffe": _INKS,
}
MIN_HEIGHT, MAX_HEIGHT = 0.6, 1.12
# The scenes drawn by hand for the three books shipped with the application.
SCENES = ("balcon", "gouter", "hauteur")
MAX_COMPANIONS = 2
MAX_OPENING = 3
MAX_QUESTIONS = 4
_LANGUAGE = re.compile(r"[a-z]{2}")
_MAX_LANGUAGES = 10


class SceneryLimits:
    ROLE = 60
    OPENING = 200
    QUESTION = 160


@dataclass(frozen=True)
class Landscape:
    sky: str = "degage"
    horizon: str = "collines"
    subject: str = "aucun"
    companions: tuple[str, ...] = ()
    foreground: str = "simple"
    # The year of the story: the kit leaves out a piece that is more recent. 0 when it is not known.
    year: int = 0
    # A tale: giant mushrooms and shooting stars are allowed.
    imaginary: bool = False
    # Moves the clouds and the trees: two books with the same words do not have the same picture.
    seed: int = 1


@dataclass(frozen=True)
class CharacterWords:
    """What a character is called and says on the pages, in one language."""

    name: str | None = None
    role: str | None = None
    opening: tuple[str, ...] = ()
    questions: tuple[str, ...] = ()


@dataclass(frozen=True)
class CharacterLook:
    palette: str
    figure: Mapping[str, str | float] = field(default_factory=dict)
    scene: str | None = None
    words: Mapping[str, CharacterWords] = field(default_factory=dict)


@dataclass(frozen=True)
class Scenery:
    landscape: Landscape
    looks: Mapping[int, CharacterLook]

    def without_name(self, position: int) -> "Scenery":
        """The name of the character changed: its translated names say something else now."""
        look = self.looks.get(position)
        if look is None:
            return self
        words = {language: replace(text, name=None) for language, text in look.words.items()}
        return replace(self, looks={**self.looks, position: replace(look, words=words)})


# ---- Reading ----


def read_scenery(raw: object, positions: Iterable[int]) -> Scenery | None:
    """The scenery of an untrusted document, for the characters at these positions."""
    if not isinstance(raw, dict) or not isinstance(raw.get("landscape"), dict):
        return None
    known = sorted(set(positions))
    looks: dict[int, dict[str, Any]] = {}
    characters = raw.get("characters")
    for item in characters if isinstance(characters, list) else []:
        position = item.get("position") if isinstance(item, dict) else None
        if type(position) is int and position in known:
            looks.setdefault(position, item)
    palettes = distinct_palettes([looks.get(position, {}).get("palette") for position in known])
    return Scenery(
        _read_landscape(raw["landscape"]),
        {
            position: CharacterLook(
                palette,
                _read_figure(looks[position].get("figure")),
                _known(looks[position].get("scene"), SCENES),
                _read_words(looks[position].get("words")),
            )
            for position, palette in zip(known, palettes, strict=True)
            if position in looks
        },
    )


def distinct_palettes(wished: Iterable[object]) -> list[str]:
    """One palette for each character, all different as long as there are enough: colors are how a reader tells them apart."""
    wishes = list(wished)
    kept = [wish if _known(wish, PALETTES) and wish not in wishes[:index] else None for index, wish in enumerate(wishes)]
    free = [palette for palette in PALETTES if palette not in kept]
    palettes: list[str] = []
    for index, palette in enumerate(kept):
        palettes.append(str(palette) if palette else free.pop(0) if free else PALETTES[index % len(PALETTES)])
    return palettes


def _read_landscape(raw: Mapping[str, Any]) -> Landscape:
    default = Landscape()
    companions = raw.get("companions")
    words = [word for word in companions if _known(word, LANDSCAPE_WORDS["companions"])] if isinstance(companions, list) else []
    return Landscape(
        sky=_known(raw.get("sky"), LANDSCAPE_WORDS["sky"]) or default.sky,
        horizon=_known(raw.get("horizon"), LANDSCAPE_WORDS["horizon"]) or default.horizon,
        subject=_known(raw.get("subject"), LANDSCAPE_WORDS["subject"]) or default.subject,
        companions=tuple(dict.fromkeys(words))[:MAX_COMPANIONS],
        foreground=_known(raw.get("foreground"), LANDSCAPE_WORDS["foreground"]) or default.foreground,
        year=_whole(raw.get("year"), -5000, 9999, default.year),
        imaginary=raw.get("imaginary") is True,
        seed=_whole(raw.get("seed"), 1, 9999, default.seed),
    )


def _read_figure(raw: object) -> dict[str, str | float]:
    if not isinstance(raw, dict):
        return {}
    figure: dict[str, str | float] = {part: raw[part] for part, words in FIGURE_WORDS.items() if _known(raw.get(part), words)}
    height = raw.get("taille")
    if isinstance(height, int | float) and not isinstance(height, bool) and math.isfinite(height):
        figure["taille"] = float(min(MAX_HEIGHT, max(MIN_HEIGHT, height)))
    return figure


def _read_words(raw: object) -> dict[str, CharacterWords]:
    words: dict[str, CharacterWords] = {}
    for language, texts in raw.items() if isinstance(raw, dict) else ():
        if not isinstance(language, str) or not _LANGUAGE.fullmatch(language) or not isinstance(texts, dict):
            continue
        role = tidy(texts.get("role"), language, SceneryLimits.ROLE)
        read = CharacterWords(
            tidy(texts.get("name"), language, CharacterLimits.NAME),
            role[:1].upper() + role[1:] if role else None,
            _read_lines(texts.get("opening"), language, SceneryLimits.OPENING, MAX_OPENING),
            _read_lines(texts.get("questions"), language, SceneryLimits.QUESTION, MAX_QUESTIONS),
        )
        if read != CharacterWords() and len(words) < _MAX_LANGUAGES:
            words[language] = read
    return words


def _read_lines(raw: object, language: str, longest: int, count: int) -> tuple[str, ...]:
    lines = [tidy(line, language, longest) for line in raw] if isinstance(raw, list) else []
    return tuple(line for line in lines if line)[:count]


def tidy(raw: object, language: str, longest: int) -> str | None:
    """One line of text without control characters, with the spaces that the language puts before its punctuation."""
    if not isinstance(raw, str):
        return None
    printable = "".join(character if character.isprintable() else " " for character in raw[: longest * 4])
    text = " ".join(printable.split()).replace("'", "\u2019")
    if language == "fr":
        text = re.sub(r" ?([?!;»]+)", "\u00a0\\1", text)
        text = re.sub(r" :", "\u00a0:", text)
        text = re.sub(r"« ?", "«\u00a0", text)
    else:
        text = re.sub(r" +([?!;:])", r"\1", text)
    return clip(text, longest).strip() or None


def _known(word: object, words: Collection[str]) -> str | None:
    return word if isinstance(word, str) and word in words else None


def _whole(number: object, lowest: int, highest: int, default: int) -> int:
    return number if type(number) is int and lowest <= number <= highest else default


# ---- Writing ----


def scenery_document(scenery: Scenery) -> dict[str, Any]:
    """The JSON that read_scenery reads back."""
    land = scenery.landscape
    return {
        "landscape": {
            "sky": land.sky,
            "horizon": land.horizon,
            "subject": land.subject,
            "companions": list(land.companions),
            "foreground": land.foreground,
            "year": land.year,
            "imaginary": land.imaginary,
            "seed": land.seed,
        },
        "characters": [
            {
                "position": position,
                "palette": look.palette,
                **({"scene": look.scene} if look.scene else {}),
                "figure": dict(look.figure),
                "words": {
                    language: {
                        **({"name": words.name} if words.name else {}),
                        **({"role": words.role} if words.role else {}),
                        "opening": list(words.opening),
                        "questions": list(words.questions),
                    }
                    for language, words in look.words.items()
                },
            }
            for position, look in sorted(scenery.looks.items())
        ],
    }


# ---- A book without a scenery ----

# Landscapes that suit any book, and plain clothes: chosen by the program, they must not say anything wrong about the story.
_PLAIN_LANDSCAPES = (
    Landscape("nuages", "collines", "demeure", ("rond", "maison"), "herbes"),
    Landscape("oiseaux", "mer", "phare", ("rocher",), "vagues"),
    Landscape("degage", "champs", "clocher", ("peuplier",), "haie"),
    Landscape("lune", "foret", "manoir", ("sapin",), "roseaux"),
    Landscape("nuages", "montagnes", "arbre", ("sapin", "rocher"), "rochers"),
    Landscape("degage", "toits", "aucun", ("lanterne",), "balustrade"),
    Landscape("oiseaux", "collines", "pont", ("peuplier",), "roseaux"),
    Landscape("etoiles", "plaine", "moulin", ("maison",), "barriere"),
)
_PLAIN_FIGURES: tuple[Mapping[str, str | float], ...] = (
    {"cheveux": "raie", "col": "haut", "objet": "livre"},
    {"corps": "fin", "cheveux": "chignon", "col": "claudine", "garni": "ceinture", "objet": "lettres"},
    {"corps": "manteau", "nez": "busque", "cheveux": "court", "col": "revers", "objet": "canne"},
    {"corps": "fin", "nez": "fin", "cheveux": "longs", "col": "chale", "objet": "bouquet", "teinte": "mil"},
    {"corps": "large", "nez": "rond", "cheveux": "court", "poils": "barbe", "col": "foulard", "objet": "outils"},
    {"nez": "court", "cheveux": "boucles", "col": "papillon", "garni": "gilet", "objet": "montre", "tissu": "mil"},
    {"corps": "rond", "nez": "rond", "cheveux": "bandeaux", "col": "dentelle", "garni": "tablier", "objet": "panier"},
    {"corps": "voute", "nez": "pointu", "cheveux": "couronne", "poils": "lunettes", "col": "cravate", "objet": "journal"},
    {"nez": "grand", "cheveux": "carre", "chapeau": "beret", "col": "marin", "garni": "rayures", "objet": "lanterne"},
    {"corps": "manteau", "cheveux": "court", "poils": "moustache", "chapeau": "melon", "col": "croise", "objet": "valise"},
)


def default_scenery(book_id: str, positions: Iterable[int]) -> Scenery:
    """A simple scenery, always the same for the same book."""
    seed = int.from_bytes(hashlib.sha256(book_id.encode()).digest()[:4], "big")
    first = seed % len(PALETTES)
    # 7 and 16 have no common divisor: the palettes of neighbours are far apart, and all are used before one comes back.
    return Scenery(
        replace(_PLAIN_LANDSCAPES[seed % len(_PLAIN_LANDSCAPES)], seed=seed % 97 + 1),
        {
            position: CharacterLook(
                PALETTES[(first + 7 * index) % len(PALETTES)],
                _PLAIN_FIGURES[(seed + index) % len(_PLAIN_FIGURES)],
            )
            for index, position in enumerate(sorted(set(positions)))
        },
    )

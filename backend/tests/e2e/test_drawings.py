"""PAPER-168: the two kits of the drawings in a real browser. The server and the scripts must speak the same words."""

from typing import Any

from playwright.sync_api import Page, expect

from livingpaper.domain.scenery import FIGURE_WORDS, LANDSCAPE_WORDS, PALETTES, SCENES
from tests.e2e.conftest import Journey

KIT_NAMES = {"sky": "CIELS", "horizon": "HORIZONS", "subject": "SUJETS", "companions": "COMPAGNONS", "foreground": "PREMIERS"}


def _names(page: Page, expression: str) -> set[str]:
    listed: Any = page.evaluate(
        f"(() => {{ const list = {expression}; return Array.isArray(list) ? list : Object.keys(list); }})()"
    )
    return set(listed)


def test_the_server_and_the_kits_know_the_same_words(page: Page) -> None:
    page.goto("/")

    assert _names(page, "Kit.PALETTES") == set(PALETTES)
    assert _names(page, "Scenes") == set(SCENES)
    for part, name in KIT_NAMES.items():
        assert _names(page, f"Kit.{name}") == set(LANDSCAPE_WORDS[part]), part
    for part, words in FIGURE_WORDS.items():
        known = {"tete": "Perso.TETES"}.get(part) or f"(Perso.LISTES.{part} || Perso.ENCRES)"
        # The human head is the one the kit draws when it is given no other.
        assert _names(page, known) | ({"humain"} if part == "tete" else set()) == set(words), part


def test_the_classes_of_the_palettes_hold_the_inks_of_the_kit(page: Page) -> None:
    page.goto("/")

    different = page.evaluate(
        """() => Object.keys(Kit.PALETTES).flatMap((name) => {
          const element = document.createElement('i');
          element.className = `ink-${name}`;
          document.body.append(element);
          const style = getComputedStyle(element);
          return Kit.encres(name).split(';').map((ink) => ink.split(':'))
            .filter(([ink, value]) => ink !== '--fig' && style.getPropertyValue(ink).trim() !== value.toLowerCase())
            .map(([ink]) => `${name} ${ink}`);
        })"""
    )

    assert different == []


def test_a_picture_is_drawn_when_it_is_about_to_be_seen_and_its_landscape_only_once(page: Page) -> None:
    page.goto("/")
    expect(page.locator(".page-head .view > svg")).to_have_count(1)
    before = page.locator(".plates symbol").count()
    page.evaluate(
        """() => {
          const land = JSON.stringify({ ciel: 'lune', horizon: 'mer', sujet: 'phare', compagnons: [], premierPlan: 'vagues' });
          const plate = (kind, top) =>
            `<span class="view ink-nuit sample" data-draw="${kind}" data-landscape='${land}' data-figure='{}' data-place="2"
              style="position:absolute;top:${top}px;width:200px;height:300px"></span>`;
          document.body.insertAdjacentHTML('beforeend', plate('slice', 0) + plate('portrait', 0) + plate('view', 9000));
          Drawings.drawAll(document);
        }"""
    )

    expect(page.locator(".sample > svg")).to_have_count(2)
    assert page.locator(".plates symbol").count() == before + 1
    page.evaluate("() => scrollTo(0, 9000)")
    expect(page.locator(".sample > svg")).to_have_count(3)
    assert page.locator(".plates symbol").count() == before + 1


def test_the_band_of_a_book_keeps_its_height_when_there_are_fewer_characters(journey: Journey) -> None:
    page = journey.page
    page.set_viewport_size({"width": 1440, "height": 900})
    journey.open_the_example()
    band = page.locator(".frieze .view").first
    ten = band.bounding_box()
    page.evaluate("() => document.querySelectorAll('.frieze li:nth-child(n + 4)').forEach((item) => item.remove())")
    three = band.bounding_box()

    assert ten is not None and three is not None
    assert three["width"] > 3 * ten["width"]
    assert abs(three["height"] - ten["height"]) < 1

"""The visual identity of the application (PAPER-16, DESIGN.md) checked on the style sheets themselves: contrast is computed from
the tokens and the palettes, colors are written once, nothing is loaded from outside the application, and one motion only. Then
what every page shows: the icon of the site (an open book) and the version. And no text promises what the application does not do (PAPER-58,
PAPER-60)."""

import json
import re
import tomllib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from livingpaper.domain.scenery import PALETTES
from livingpaper.web.config import REPOSITORY_ROOT, WEB

STATIC = WEB / "static"
ALL_CSS = ["tokens.css", "palettes.css", "base.css", "components.css", "drawings.css", "pages.css", "chat.css", "design.css"]
COLOR_FILES = {"tokens.css", "palettes.css"}
COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
TOKEN = re.compile(r"--([a-z0-9-]+)\s*:\s*([^;]+);")
COLOR_LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|\boklch\(|\blab\(|\bhwb\(")


def css(name: str) -> str:
    return (STATIC / "css" / name).read_text(encoding="utf-8")


def without_comments(text: str) -> str:
    return COMMENT.sub("", text)


def all_css(strip: bool = True) -> str:
    text = "".join(css(name) for name in ALL_CSS)
    return without_comments(text) if strip else text


def tokens() -> dict[str, str]:
    return {match.group(1): match.group(2).strip() for match in TOKEN.finditer(without_comments(css("tokens.css")))}


# ---- Contrast (WCAG 2.x) ----


def luminance(color: str) -> float:
    assert re.fullmatch(r"#[0-9a-fA-F]{6}", color), "a color token is written as #rrggbb so that its contrast can be checked"

    def channel(start: int) -> float:
        value = int(color[start : start + 2], 16) / 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5)


def contrast(foreground: str, background: str) -> float:
    a, b = luminance(foreground), luminance(background)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


# Each pair is a text color on the ground it is used on, with the minimum ratio it must reach. 4.5 is WCAG AA for text; 7 is
# AAA, which body text and controls reach; 3 is AA for the border of a control.
@pytest.mark.parametrize(
    ("foreground", "background", "minimum"),
    [
        ("color-ink", "color-paper", 7),
        ("color-ink-soft", "color-paper", 7),
        ("color-ink-faint", "color-paper", 4.5),
        ("color-ink", "color-wash", 7),
        ("color-ink-faint", "color-wash", 4.5),
        ("color-paper", "color-ink", 7),
        ("color-error", "color-paper", 4.5),
        ("color-error", "color-error-wash", 4.5),
        ("color-success", "color-paper", 4.5),
        ("color-success", "color-success-wash", 4.5),
        ("color-warning", "color-paper", 4.5),
        ("color-warning", "color-warning-wash", 4.5),
        ("color-ink-soft", "color-wash", 7),
        ("color-rule-strong", "color-paper", 3),
    ],
)
def test_every_text_and_control_color_meets_its_contrast_ratio_on_its_ground(
    foreground: str, background: str, minimum: float
) -> None:
    declared = tokens()

    assert contrast(declared[foreground], declared[background]) >= minimum, f"{foreground} on {background}"


def palettes() -> dict[str, dict[str, str]]:
    rules = re.findall(r"\.ink-([a-z]+)\s*\{([^}]*)\}", without_comments(css("palettes.css")))
    return {name: {match.group(1): match.group(2).strip() for match in TOKEN.finditer(rule)} for name, rule in rules}


def test_there_is_a_class_of_inks_for_each_palette_of_the_sceneries() -> None:
    assert set(palettes()) == set(PALETTES)
    assert {frozenset(inks) for inks in palettes().values()} == {
        frozenset(
            ["s1", "s2", "s3", "a", "loin", "mil", "pres", "sol", "mur", "omb", "toit", "lum", "ble", "nuit", "clair", "fond"]
        )
    }


@pytest.mark.parametrize("palette", PALETTES)
def test_every_palette_can_be_read(palette: str) -> None:
    inks, declared = palettes()[palette], tokens()

    assert contrast(declared["color-paper"], inks["sol"]) >= 7, "white words on the ground, and the ground as an ink on paper"
    assert contrast(inks["sol"], declared["color-wash"]) >= 4.5, "a quiet button under the pointer"
    assert contrast(inks["clair"], inks["sol"]) >= 4.5, "a light button on the ground"


def test_the_paper_is_white_and_the_ink_is_black_or_nearly_black() -> None:
    declared = tokens()

    assert declared["color-paper"].lower() == "#ffffff"  # The owner's decision: black on white.
    assert contrast(declared["color-ink"], "#000000") < 1.5, "the ink is black or very nearly"


# ---- Written once ----


def test_colors_are_written_only_in_the_tokens() -> None:
    for name in ALL_CSS:
        if name not in COLOR_FILES:
            assert COLOR_LITERAL.findall(without_comments(css(name))) == [], (
                f"{name} must use the color tokens, not a color value"
            )


def test_every_token_used_in_the_style_sheets_is_defined() -> None:
    used = set(re.findall(r"var\(--([a-z0-9-]+)", all_css()))

    inks = set().union(*palettes().values())
    # drawings.css keeps four inks of the day aside, to make them lighter at night.
    local = {"day-sol", "day-pres", "day-mil", "day-toit"}
    # chat.css: the joints of the pose, the frame of the picture on a phone, and what chat.js measures.
    local |= {"neck", "arm", "forearm", "bust", "seat", "table", "bar", "vignette", "scene", "frame", "moon", "visible-height"}
    assert sorted(used - tokens().keys() - inks - local) == [], "every var(--token) must be declared in tokens.css"


def test_every_color_token_is_used_so_no_dead_color_stays_in_the_system() -> None:
    text = all_css(strip=False)

    dead = [token for token in tokens() if token.startswith("color-") and f"var(--{token})" not in text]
    assert dead == [], "a color that nothing uses should be removed from tokens.css"


# ---- Typography ----


def test_the_reading_measure_is_between_60_and_75_characters() -> None:
    measure = tokens()["measure"]

    assert re.fullmatch(r"\d+ch", measure)
    assert 60 <= int(measure[:-2]) <= 75


# ---- Nothing from outside, nothing that moves ----


def test_the_style_sheets_load_nothing_from_outside_the_application() -> None:
    for name in ALL_CSS:
        text = css(name).lower()
        assert "http://" not in text and "https://" not in text and "@import" not in text, name


def test_every_font_the_style_sheets_declare_is_served_by_the_application_with_its_license() -> None:
    # The style sheet is in /css, so "../fonts/x.woff2" is /fonts/x.woff2 (it works under a path prefix too).
    names = set(re.findall(r"""url\(\s*["']?\.\./fonts/([^"')\s]+)["']?\s*\)""", css("base.css")))

    assert names
    for name in names:
        assert (STATIC / "fonts" / name).is_file(), name
    assert (STATIC / "fonts" / "OFL.txt").is_file()


def test_the_animations_only_say_what_is_at_work_and_the_reduced_motion_preference_is_respected() -> None:
    """No decoration: the dots of an analysis at work (PAPER-104), and a character that is writing its reply (PAPER-170)."""
    text = all_css()

    assert re.findall(r"@keyframes\s+([a-z-]+)", text, re.IGNORECASE) == ["toc-walk", "chat-hand", "chat-dots"]
    assert [m.group(0) for m in re.finditer(r"\banimation(-name)?\s*:(?!\s*none)[^;]+;", text)] == [
        "animation: toc-walk 900ms linear infinite;",
        "animation: chat-hand 550ms ease-in-out infinite alternate;",
        "animation: chat-dots 1200ms steps(4, jump-none) infinite;",
    ]
    chat = css("chat.css")
    moving = chat[chat.index("@media (prefers-reduced-motion: no-preference)") : chat.index("@keyframes")]
    assert chat.count("animation:") == moving.count("animation:") and chat.count("transition:") == moving.count("transition:")
    # Only with JavaScript, which keeps the page up to date, and only for who has not asked for less motion.
    assert re.search(
        r"@media \(prefers-reduced-motion: no-preference\) \{\s*\.js \.toc__item--now \.toc__dots \{\s*animation: toc-walk", text
    )
    assert "prefers-reduced-motion: reduce" in text


def test_the_style_sheets_do_not_depend_on_bootstrap() -> None:
    assert "bootstrap" not in all_css(strip=False).lower()
    assert list(STATIC.rglob("*bootstrap*")) == []


def test_the_focus_indicator_is_never_removed_without_a_replacement() -> None:
    text = all_css()

    # "outline: none" is only acceptable on :focus when :focus-visible draws the ring: the rule below must exist.
    assert ":focus-visible" in text
    assert re.findall(r"outline\s*:\s*(none|0)\b", text) == [], "never remove the outline: restyle it"


# ---- The icon of the site, and the version ----


@pytest.mark.parametrize(
    ("page", "icon"),
    [
        ("/", "/favicon.svg"),
        ("/", "/favicon.ico"),
        ("/", "/apple-touch-icon.png"),
        ("/settings", "/favicon.svg"),
        ("/examples", "/favicon.svg"),
    ],
)
def test_every_page_declares_the_icon(client: TestClient, page: str, icon: str) -> None:
    assert f'href="{icon}' in client.get(page).text


@pytest.mark.parametrize(
    ("path", "content_types"),
    [
        ("/favicon.svg", {"image/svg+xml"}),
        ("/favicon.ico", {"image/x-icon", "image/vnd.microsoft.icon"}),
        ("/apple-touch-icon.png", {"image/png"}),
    ],
)
def test_the_icons_are_served(client: TestClient, path: str, content_types: set[str]) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].split(";")[0] in content_types


def project_version() -> str:
    pyproject = tomllib.loads((Path(__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8"))
    return str(pyproject["project"]["version"])


def test_the_project_defines_a_version_shown_at_the_foot_of_every_page_without_build_metadata(client: TestClient) -> None:
    """The version is written once, in pyproject.toml (PAPER-20)."""
    version = project_version()
    html = client.get("/", headers={"Accept-Language": "en"}).text

    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    assert f"version {version}" in html
    assert f"{version}+" not in html


# ---- Truthful texts ----


def texts(language: str) -> dict[str, str]:
    return dict(json.loads((WEB / "translations" / f"{language}.json").read_text(encoding="utf-8")))


@pytest.mark.parametrize("language", ["en", "fr"])
def test_the_leads_do_not_promise_what_the_application_does_not_do(language: str) -> None:
    # Reading the examples works without a key, the chat does not; not every server that speaks the OpenAI API will do.
    examples, settings = texts(language)["examples.lead"].lower(), texts(language)["settings.lead"].lower()

    assert "try livingpaper" not in examples and "essayer livingpaper" not in examples
    assert "will do" not in settings and "convient" not in settings


@pytest.mark.parametrize("file", ["README.md", "CONTRIBUTING.md", "ROADMAP.md", "AGENTS.md"])
def test_the_documentation_does_not_promise_to_try_the_application_without_a_key(file: str) -> None:
    text = (REPOSITORY_ROOT / file).read_text(encoding="utf-8").lower()

    for promise in [
        "tried without a key",
        "try it without a key",
        "try the application without a key",
        "try livingpaper without a key",
    ]:
        assert promise not in text

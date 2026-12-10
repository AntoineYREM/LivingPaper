import pytest

from livingpaper.web.localization.languages import SUPPORTED_LANGUAGES, OfferedLanguages, find_supported, resolve_language

BOTH = OfferedLanguages.parse("en,fr")


def test_the_supported_languages_are_english_first_with_their_own_names() -> None:
    assert [(language.code, language.native_name) for language in SUPPORTED_LANGUAGES] == [("en", "English"), ("fr", "Français")]


@pytest.mark.parametrize(
    ("code", "expected"),
    [("fr", True), ("FR", True), (" en ", True), ("de", False), ("", False), (None, False), ("fr-FR", False)],
)
def test_find_supported_recognizes_only_the_supported_codes(code: str | None, expected: bool) -> None:
    assert (find_supported(code) is not None) is expected


# ---- The offered languages (the LANGUAGES setting) ----


@pytest.mark.parametrize("setting", [None, "", "   ", "en"])
def test_without_a_setting_only_english_is_offered(setting: str | None) -> None:
    offered = OfferedLanguages.parse(setting)

    assert offered.codes == ("en",)
    assert not offered.can_switch


@pytest.mark.parametrize("setting", ["en,fr", " fr , EN ", "fr", "fr,fr,en"])
def test_english_is_always_offered_first_and_each_language_once(setting: str) -> None:
    offered = OfferedLanguages.parse(setting)

    assert offered.codes == ("en", "fr")
    assert offered.can_switch


@pytest.mark.parametrize("setting", ["de", "en,zz", "../fr"])
def test_an_unknown_language_stops_the_application_with_a_clear_message(setting: str) -> None:
    with pytest.raises(ValueError, match="LANGUAGES") as error:
        OfferedLanguages.parse(setting)

    assert "Known languages: en, fr" in str(error.value)


def test_when_only_english_is_offered_the_cookie_and_the_browser_are_ignored() -> None:
    assert resolve_language("fr", "fr-FR,fr", OfferedLanguages.parse(None)) == "en"


def test_when_french_is_offered_the_cookie_and_the_browser_count() -> None:
    assert resolve_language("fr", None, BOTH) == "fr"
    assert resolve_language(None, "fr-FR", BOTH) == "fr"


# ---- Which language a visitor gets ----


@pytest.mark.parametrize(("cookie", "header"), [(None, None), ("", ""), ("   ", "   ")])
def test_nothing_known_gives_english(cookie: str | None, header: str | None) -> None:
    assert resolve_language(cookie, header, BOTH) == "en"


@pytest.mark.parametrize("cookie", ["fr", "FR", "  fr  ", "Fr"])
def test_the_chosen_language_wins_over_the_browser(cookie: str) -> None:
    assert resolve_language(cookie, "en-US,en", BOTH) == "fr"


@pytest.mark.parametrize("cookie", ["de", "zz", "fr-FR", "french", "../en", "fr; Path=/"])
def test_a_cookie_that_is_not_a_supported_language_is_ignored(cookie: str) -> None:
    assert resolve_language(cookie, "en", BOTH) == "en"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("fr-FR,fr;q=0.9,en;q=0.8", "fr"),
        ("en-US,en;q=0.9,fr;q=0.8", "en"),
        ("fr", "fr"),
        ("fr-CA", "fr"),
        ("FR-ca", "fr"),
        ("  fr-BE ; q=0.8 ", "fr"),
        ("de,fr;q=0.5", "fr"),
        ("de, es;q=0.8, fr;q=0.2", "fr"),
        ("fr;q=0.2, en;q=0.9", "en"),
        ("en;q=0.5, fr;q=0.9", "fr"),
    ],
)
def test_the_browser_language_is_chosen_by_its_preference_order(header: str, expected: str) -> None:
    assert resolve_language(None, header, BOTH) == expected


@pytest.mark.parametrize(
    "header", ["de, es", "*", "de, *;q=0.5", "fr;q=0", "fr;q=0, en;q=0", "frx", "x-fr", "fr;q=abc", ";;;,,,", "fr;q=1.5"]
)
def test_a_language_we_never_offer_or_one_the_browser_refuses_gives_english(header: str) -> None:
    assert resolve_language(None, header, BOTH) == "en"


def test_a_same_quality_keeps_the_order_of_the_header() -> None:
    assert resolve_language(None, "fr;q=0.8, en;q=0.8", BOTH) == "fr"
    assert resolve_language(None, "en;q=0.8, fr;q=0.8", BOTH) == "en"


def test_a_huge_or_hostile_header_never_breaks_anything() -> None:
    assert resolve_language(None, "x," * 100_000 + "fr", BOTH) == "en"
    assert resolve_language(None, ";q=" * 10_000, BOTH) == "en"

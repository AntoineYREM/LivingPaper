"""PAPER-111 and PAPER-112: the settings and the models of a provider, in a real browser, with and without script. PAPER-37: a
refused form without script is seen at once."""

from typing import Any

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import Journey


def test_the_search_answers_as_one_types_and_keeping_a_model_does_not_reload_the_page(journey: Journey) -> None:
    page = journey.page
    journey.connect_the_fake_provider()
    models = page.locator("#model-results .model")
    expect(models).to_have_count(2)
    page.evaluate("() => window.stillThere = true")

    page.locator("#model-search").press_sequentially("fake")

    expect(models).to_have_count(1)
    expect(page.locator("#model-search")).to_be_focused()
    page.get_by_role("button", name="Keep fake-model").click()
    expect(page.get_by_text("fake-model was kept.")).to_be_visible()
    expect(page.locator("#model-done")).to_contain_text("1 model kept")
    expect(page.get_by_role("button", name="Remove fake-model from your models")).to_be_focused()
    assert page.evaluate("() => window.stillThere === true"), "the page was loaded again"


def test_a_list_of_the_settings_is_searched_walked_with_the_arrows_and_closed_with_escape(journey: Journey) -> None:
    page = journey.page
    journey.add_the_fake_model()
    page.goto("/settings")
    picker = page.locator(".role[data-use=chat] .picker")
    picker.locator("summary").click()
    search = picker.locator("[data-picker-search]")
    expect(search).to_be_focused()

    search.fill("nothing like it")
    expect(picker.locator(".picker__nothing")).to_be_visible()
    search.fill("fake")
    search.press("ArrowDown")
    expect(picker.locator(".option")).to_be_focused()
    page.keyboard.press("Escape")

    expect(search).to_be_hidden()
    expect(picker.locator("summary")).to_be_focused()


class TestWithoutScript:
    """On a phone, with no script: everything is a link or a form, and nothing is wider than the screen."""

    @pytest.fixture
    def context_options(self) -> dict[str, Any]:
        return {"viewport": {"width": 390, "height": 844}, "java_script_enabled": False}

    @pytest.mark.parametrize("width", [390, 360])
    def test_a_provider_is_connected_its_models_searched_one_kept_and_chosen(self, journey: Journey, width: int) -> None:
        page = journey.page
        page.set_viewport_size({"width": width, "height": 844})
        journey.connect_the_fake_provider()
        assert journey.overflow_x() == 0, page.url

        page.locator("#model-search").fill("fake")
        page.get_by_role("button", name="Search", exact=True).click()
        expect(page.locator("#model-results .model")).to_have_count(1)
        page.get_by_role("button", name="Keep fake-model").click()
        expect(page.get_by_text("fake-model was kept.")).to_be_visible()
        page.get_by_role("link", name="Done", exact=True).click()
        assert journey.overflow_x() == 0, page.url

        chat = page.locator(".role[data-use=chat]")
        chat.locator("summary").click()
        assert journey.overflow_x() == 0, page.url
        chat.get_by_role("button", name="Use none").click()

        expect(page.get_by_text("Nothing is chosen for chat.")).to_be_visible()
        expect(chat).to_contain_text("No model: this is off")

    def test_a_refused_form_shows_its_summary_on_the_screen_with_the_focus_and_leads_to_the_field(self, journey: Journey) -> None:
        page, llm = journey.page, journey.llm
        llm.refuse_everything = True
        page.goto("/settings")
        page.get_by_role("link", name="Other", exact=True).click()
        page.locator("#add-name").fill("My server")
        page.locator("#add-url").fill(llm.base_url)
        page.locator("#add-key").fill("wrong-key-not-a-secret")
        page.get_by_role("button", name="Connect and see the models").click()

        summary = page.locator("#error-summary")
        expect(summary).to_be_focused()
        expect(summary).to_be_in_viewport()
        expect(summary).to_contain_text("The provider was not added")

        page.get_by_role("link", name="Go to the field to correct").click()

        expect(page.locator("#add-key")).to_be_in_viewport()
        assert page.url.endswith("#add-key")

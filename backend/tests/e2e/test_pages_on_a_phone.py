"""The journeys on a phone (390 x 844 points, touch, a pixel ratio of 2): the page never scrolls sideways, and what the user needs
is inside the screen. PAPER-104: the progress of an analysis as a table of contents, which moves only while something is at work."""

from typing import Any

import pytest
from playwright.sync_api import Locator, Response, expect

from tests.e2e.conftest import PHONE, Journey
from tests.e2e.fake_llm import REPLY

BOOK = "Le Malade imaginaire"


@pytest.fixture
def context_options() -> dict[str, Any]:
    return PHONE


def test_every_page_of_the_journey_fits_the_screen_and_the_chat_works(journey: Journey) -> None:
    page = journey.page

    def should_fit(what: str) -> None:
        overflow = journey.overflow_x()
        assert overflow <= 0, f'the page "{what}" scrolls sideways by {overflow} px on a phone'

    journey.add_the_fake_model()
    should_fit("settings")
    page.goto("/")
    should_fit("library")
    page.goto("/examples")
    should_fit("examples")
    page.get_by_role("link", name=BOOK).first.click()
    expect(page.get_by_text("This book is an example, and is read only")).to_be_visible()
    should_fit("book")
    journey.open_the_chat_of_the_first_character()
    should_fit("chat")

    # The composer is inside the screen, and a message can be sent by touch.
    send = page.get_by_role("button", name="Send")
    box = send.bounding_box()
    assert box is not None
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390, "the Send button is outside the screen"
    page.locator("#chat-message").fill("Bonjour !")
    send.tap()
    expect(page.locator("#chat-log")).to_contain_text(REPLY)
    should_fit("chat with a conversation")


# ---- The way to a conversation ----


def test_the_way_back_is_easy_to_touch_and_close_to_the_title(journey: Journey) -> None:
    """PAPER-48."""
    journey.open_the_example(BOOK)

    back = journey.page.locator(".crumb a").bounding_box()
    title = journey.page.locator("h1").bounding_box()

    assert back is not None and title is not None
    assert back["height"] >= 43.5
    assert 0 <= title["y"] - (back["y"] + back["height"]) <= 16


def should_be_on_the_first_screen(button: Locator) -> None:
    expect(button).to_be_visible()
    box = button.bounding_box()
    assert box is not None
    assert box["y"] + box["height"] <= 844, "the first chat button is under the first screen"


def test_from_an_empty_library_the_first_chat_button_is_on_the_first_screen_of_the_book_and_of_the_sheet(
    journey: Journey,
) -> None:
    """PAPER-100."""
    page = journey.page
    journey.add_the_fake_model()
    page.goto("/")
    page.get_by_role("link", name="Try an example").tap()
    page.get_by_role("link", name=BOOK).first.click()
    expect(page.locator("h1")).to_have_text(BOOK)

    should_be_on_the_first_screen(page.locator("a[href$='/chat']").first)
    page.locator(".cast__link").first.tap()
    expect(page.locator("#profile")).to_be_visible()
    should_be_on_the_first_screen(page.locator("a[href$='/chat']").first)


@pytest.mark.parametrize(("width", "beside"), [(390, False), (1280, True)])
def test_the_cast_puts_the_actions_beside_the_name_only_when_there_is_room(journey: Journey, width: int, beside: bool) -> None:
    """The name and the actions share a line on a computer; on a phone the actions come under the description."""
    journey.add_the_fake_model()
    journey.page.set_viewport_size({"width": width, "height": 844})
    journey.open_the_example(BOOK)

    entry = journey.page.locator(".cast__entry").first
    name = entry.locator(".cast__name").bounding_box()
    note = entry.locator(".cast__note").bounding_box()
    actions = entry.locator(".cast__actions").bounding_box()
    row = entry.bounding_box()

    assert name is not None and note is not None and actions is not None and row is not None
    assert (actions["y"] < note["y"]) == beside
    assert name["y"] < note["y"], "the name comes before the description"
    assert actions["y"] + actions["height"] <= row["y"] + row["height"]


# ---- The contents of an analysis ----


class TestTheContentsOfAnAnalysis:
    @pytest.fixture
    def context_options(self) -> dict[str, Any]:
        return {"viewport": {"width": 390, "height": 844}}

    @staticmethod
    def moving(journey: Journey) -> int:
        return int(journey.page.evaluate("document.getAnimations().length"))

    def test_the_chapter_at_work_moves_through_the_refreshes_until_the_characters_appear(self, journey: Journey) -> None:
        page = journey.page
        at_work = page.locator(".toc__item--now")
        journey.add_the_fake_model()
        journey.llm.hold_the_analysis()
        journey.send_the_test_book()

        expect(page.locator("h2#progress")).to_have_text("Analysis in progress")
        expect(at_work).to_have_count(1)
        expect(at_work).to_contain_text("Reading the book")
        expect(page.locator(".toc__item")).to_have_count(5)
        assert self.moving(journey) == 1
        assert journey.overflow_x() <= 0

        # The page asks for its progress and updates what changed: the dots that move are the same ones, still moving.
        dots = at_work.locator(".toc__dots").element_handle()

        def is_progress(response: Response) -> bool:
            return "handler=Progress" in response.url

        for _ in range(2):
            with page.expect_response(is_progress):
                pass
        assert dots.evaluate("node => node.isConnected && node.getAnimations().length === 1"), (
            "the refresh started the motion again"
        )

        journey.llm.release()
        expect(page.get_by_role("heading", name="Marguerite Voss")).to_be_visible()
        expect(page.locator(".toc")).to_have_count(0)
        # What the model chose at the end of the analysis (PAPER-172).
        expect(page.get_by_text("Nobody comes here. It is very well lit, though.").first).to_be_visible()

    def test_nothing_moves_for_who_asks_for_less_motion(self, journey: Journey) -> None:
        journey.page.emulate_media(reduced_motion="reduce")
        journey.add_the_fake_model()
        journey.llm.hold_the_analysis()
        journey.send_the_test_book()

        expect(journey.page.locator(".toc__item--now")).to_have_count(1)
        assert self.moving(journey) == 0
        journey.llm.release()

    def test_nothing_moves_when_the_page_can_no_longer_follow(self, journey: Journey) -> None:
        page = journey.page
        journey.add_the_fake_model()
        journey.llm.hold_the_analysis()
        journey.send_the_test_book()
        expect(page.locator(".toc__item--now")).to_have_count(1)

        page.route("**/*handler=Progress*", lambda route: route.abort())
        expect(page.locator("#book-progress.is-stale")).to_have_count(1)
        assert self.moving(journey) == 0

        page.unroute("**/*handler=Progress*")
        expect(page.locator("#book-progress.is-stale")).to_have_count(0)
        assert self.moving(journey) == 1
        journey.llm.release()

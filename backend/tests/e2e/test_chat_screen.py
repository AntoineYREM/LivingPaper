"""PAPER-43: the chat on a small screen, from its empty conversation to a conversation under way. The page never scrolls: the
conversation does, inside its window, and the Send button stays on the screen. PAPER-101: how a conversation ends."""

import re
from typing import Any

import pytest
from playwright.sync_api import Dialog, expect

from tests.e2e.conftest import PHONE, Journey
from tests.e2e.fake_llm import FIRST_PIECE, REPLY

STARTER = "What do you want most?"
CUT = "Interrupted: the rest of this reply did not arrive."


@pytest.fixture
def context_options() -> dict[str, Any]:
    return PHONE


def open_the_chat(journey: Journey) -> None:
    journey.add_the_fake_model()
    journey.page.goto("/examples")
    journey.page.get_by_role("link", name="Le Malade imaginaire").first.click()
    journey.open_the_chat_of_the_first_character()


def should_hold_in_the_screen(journey: Journey, height: int, what: str) -> None:
    overflow = journey.overflow_y()
    assert overflow <= 0, f"the page scrolls by {overflow} px with {what}"
    box = journey.page.get_by_role("button", name="Send").bounding_box()
    assert box is not None
    assert box["y"] >= 0 and box["y"] + box["height"] <= height, f"the Send button is outside the screen with {what}"


def height_of_the_field(journey: Journey) -> float:
    return float(journey.page.locator("#chat-message").evaluate("field => field.getBoundingClientRect().height"))


# ---- The chat on a small screen ----


@pytest.mark.parametrize(("width", "height"), [(390, 844), (360, 640)])
def test_the_page_does_not_scroll_and_send_stays_on_the_screen(journey: Journey, width: int, height: int) -> None:
    page = journey.page
    open_the_chat(journey)
    page.set_viewport_size({"width": width, "height": height})

    expect(page.locator(".masthead")).to_be_hidden()
    should_hold_in_the_screen(journey, height, "an empty conversation")

    page.locator("#chat-message").fill("One line\nTwo lines\nThree lines\nFour lines\nFive lines\nSix lines\nSeven lines")
    should_hold_in_the_screen(journey, height, "a long message being written")

    page.get_by_role("button", name="Send").tap()
    expect(page.locator("#chat-log")).to_contain_text(REPLY)
    journey.say("And then?")
    expect(page.locator(".message--character")).to_have_count(2)
    should_hold_in_the_screen(journey, height, "a conversation")


def test_an_opening_is_sent_at_once_and_the_introduction_leaves(journey: Journey) -> None:
    page = journey.page
    open_the_chat(journey)
    asked = journey.llm.chat_requests

    page.get_by_role("button", name=STARTER).tap()

    expect(page.locator(".message--user")).to_have_text(re.compile(re.escape(STARTER)))
    expect(page.locator("#chat-log")).to_contain_text(REPLY)
    expect(page.locator("#chat-intro")).to_be_hidden()
    expect(page.locator("#chat-message")).to_have_value("")
    assert journey.llm.chat_requests == asked + 1
    assert STARTER in journey.llm.bodies[-1]


def test_an_opening_leaves_what_was_being_written_in_the_field(journey: Journey) -> None:
    page = journey.page
    open_the_chat(journey)
    page.locator("#chat-message").fill("My own words")

    page.get_by_role("button", name=STARTER).tap()

    expect(page.locator("#chat-log")).to_contain_text(REPLY)
    expect(page.locator("#chat-message")).to_have_value("My own words")


def test_when_the_first_message_fails_the_introduction_comes_back(journey: Journey) -> None:
    page = journey.page
    open_the_chat(journey)
    journey.llm.refuse_the_chat = True

    journey.say("Anyone there?")

    expect(page.locator("#chat-error")).to_be_visible()
    expect(page.locator("#chat-intro")).to_be_visible()
    expect(page.locator("#chat-message")).to_have_value("Anyone there?")


# A browser that cannot size a field to its text by itself: the script does it.
@pytest.mark.parametrize("without_field_sizing", [False, True])
def test_the_field_is_one_line_grows_with_the_text_then_stops_and_shrinks_once_sent(
    journey: Journey, without_field_sizing: bool
) -> None:
    page = journey.page
    if without_field_sizing:
        page.add_init_script(
            "const supports = CSS.supports.bind(CSS); CSS.supports = (...args) => args[0] === 'field-sizing' ? false : supports(...args);"
        )
    open_the_chat(journey)
    if without_field_sizing:
        page.add_style_tag(content=".chat__composer .textarea { field-sizing: fixed !important; }")

    one_line = height_of_the_field(journey)
    assert 40 <= one_line <= 52

    page.locator("#chat-message").fill("One\nTwo\nThree")
    assert height_of_the_field(journey) > one_line + 30

    page.locator("#chat-message").fill("\n".join(["Another line"] * 30))
    assert height_of_the_field(journey) <= 145  # 9rem, then the text scrolls inside the field.

    page.get_by_role("button", name="Send").tap()
    expect(page.locator("#chat-log")).to_contain_text(REPLY)
    assert abs(height_of_the_field(journey) - one_line) <= 1


# ---- The end of a conversation ----


def say_and_cut(journey: Journey, message: str) -> None:
    """The model writes the first piece of its reply, then the connection drops."""
    page, llm = journey.page, journey.llm
    llm.hold_the_chat_after_the_first_piece()
    journey.say(message)
    expect(page.locator("#chat-log")).to_contain_text(FIRST_PIECE.strip())
    llm.cut_the_chat = True
    llm.release()
    expect(page.locator("#chat-error")).to_be_visible()
    llm.cut_the_chat = False


@pytest.mark.parametrize(("width", "height"), [(390, 844), (360, 640)])
def test_a_reply_that_is_cut_stays_and_says_so_with_the_error_in_the_conversation_and_send_on_the_screen(
    journey: Journey, width: int, height: int
) -> None:
    page = journey.page
    open_the_chat(journey)
    page.set_viewport_size({"width": width, "height": height})

    say_and_cut(journey, "Why do you never tell her yourself?")

    reply = page.locator(".message--character")
    expect(reply).to_have_count(1)
    expect(reply).to_contain_text(FIRST_PIECE.strip())
    expect(reply).to_contain_text(CUT)
    expect(reply).to_have_class(re.compile("message--cut"))
    expect(page.locator(".message--user")).to_have_count(1)
    expect(page.locator("#chat-window #chat-error")).to_be_in_viewport()
    expect(page.locator("#chat-message")).to_have_value("Why do you never tell her yourself?")
    assert journey.overflow_y() <= 0, "the page scrolls while an error is shown"
    send = page.get_by_role("button", name="Send").bounding_box()
    assert send is not None
    assert send["y"] + send["height"] <= height, "the Send button is under the screen"


def test_the_next_message_does_not_carry_the_interrupted_reply(journey: Journey) -> None:
    page = journey.page
    open_the_chat(journey)
    say_and_cut(journey, "First try")

    journey.say("Second try")
    expect(page.locator("#chat-log")).to_contain_text(REPLY)

    sent = journey.llm.bodies[-1]
    assert "Second try" in sent
    assert "First try" not in sent
    assert FIRST_PIECE.strip() not in sent
    expect(page.locator("#chat-error")).to_be_hidden()
    expect(page.locator(".message--cut")).to_have_count(1)  # What was received stays on the page.


def test_an_error_in_an_empty_conversation_is_seen_under_the_introduction_on_a_small_screen(journey: Journey) -> None:
    page = journey.page
    open_the_chat(journey)
    page.set_viewport_size({"width": 360, "height": 640})
    journey.llm.refuse_the_chat = True

    journey.say("Anyone there?")

    expect(page.locator("#chat-error")).to_be_in_viewport()
    expect(page.locator(".message")).to_have_count(0)


def test_with_no_message_the_way_back_leaves_at_once(journey: Journey) -> None:
    open_the_chat(journey)

    journey.page.locator(".chat-head__back").click()

    expect(journey.page.locator("#profile")).to_be_visible()


def test_once_something_was_said_the_way_back_asks_stay_keeps_the_conversation_and_leave_goes(journey: Journey) -> None:
    page = journey.page
    question, back = page.locator("#chat-leave"), page.locator(".chat-head__back")
    open_the_chat(journey)
    journey.say("Bonjour !")
    expect(page.locator("#chat-log")).to_contain_text(REPLY)
    expect(question).to_be_hidden()
    browser_dialogs: list[str] = []

    def dismiss(dialog: Dialog) -> None:
        browser_dialogs.append(dialog.type)
        dialog.dismiss()

    page.on("dialog", dismiss)

    # With the keyboard: the question opens on "Stay", Escape closes it and gives the focus back to the way back.
    back.focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("alertdialog", name="Leave this conversation?")).to_be_visible()
    expect(page.get_by_role("button", name="Stay")).to_be_focused()
    page.keyboard.press("Escape")
    expect(question).to_be_hidden()
    expect(back).to_be_focused()

    back.click()
    page.get_by_role("button", name="Stay").click()
    expect(question).to_be_hidden()
    expect(page.locator("#chat-log")).to_contain_text(REPLY)

    back.click()
    page.get_by_role("link", name="Leave and lose it").click()
    expect(page.locator("#profile")).to_be_visible()
    assert browser_dialogs == []  # The reader already said yes: the browser does not ask again.


def test_closing_or_reloading_the_conversation_makes_the_browser_ask(journey: Journey) -> None:
    page = journey.page
    open_the_chat(journey)
    journey.say("Bonjour !")
    expect(page.locator("#chat-log")).to_contain_text(REPLY)

    with page.expect_event("dialog", timeout=10_000) as asked:
        page.evaluate("setTimeout(() => location.reload(), 0)")
    dialog = asked.value
    assert dialog.type == "beforeunload"
    dialog.dismiss()
    expect(page.locator("#chat-log")).to_contain_text(REPLY)


# ---- PAPER-170: the character, the ideas and the other characters ----


def test_the_line_under_the_name_says_that_the_character_listens_then_writes(journey: Journey) -> None:
    page = journey.page
    open_the_chat(journey)
    chat, status = page.locator("#chat"), page.locator("#chat-status")
    at_rest = status.inner_text()
    expect(chat).to_have_attribute("data-phase", "opening")

    page.locator("#chat-message").fill("Bon")
    expect(status).to_have_text("is listening")
    journey.llm.hold_the_chat_after_the_first_piece()
    page.get_by_role("button", name="Send").tap()
    expect(status).to_have_text("is writing…")
    expect(chat).to_have_attribute("data-phase", "talk")
    journey.llm.release()
    expect(status).to_have_text(at_rest)


def test_the_only_drawing_beside_the_talk_is_the_portrait_of_the_character(journey: Journey) -> None:
    """PAPER-173: nothing is drawn behind the messages."""
    page = journey.page
    open_the_chat(journey)

    expect(page.locator(".chat-head .avatar > svg")).to_be_visible()
    assert page.locator("#chat-talk [data-draw]").count() == 1


def test_the_ideas_come_back_with_their_button_without_the_one_already_sent(journey: Journey) -> None:
    page = journey.page
    open_the_chat(journey)
    page.get_by_role("button", name=STARTER).tap()
    expect(page.locator("#chat-log")).to_contain_text(REPLY)
    expect(page.locator("#chat-intro")).to_be_hidden()

    ideas = page.get_by_role("button", name="Ideas")
    ideas.tap()

    expect(ideas).to_have_attribute("aria-expanded", "true")
    expect(page.locator(".chat__starter")).to_have_count(2)
    expect(page.get_by_role("button", name=STARTER)).to_have_count(0)
    expect(page.locator(".chat__starter").last).to_be_in_viewport()


def test_the_other_characters_are_in_a_drawer_and_choosing_one_asks_before_the_talk_is_lost(journey: Journey) -> None:
    page = journey.page
    open_the_chat(journey)
    journey.say("Bonjour !")
    expect(page.locator("#chat-log")).to_contain_text(REPLY)
    drawer, opener = page.locator("#chat-contacts"), page.get_by_role("button", name="Characters")
    expect(drawer).to_be_hidden()

    opener.tap()
    expect(drawer).to_be_visible()
    page.keyboard.press("Escape")
    expect(drawer).to_be_hidden()
    expect(opener).to_be_focused()

    opener.tap()
    other = drawer.locator(".contacts__link:not([aria-current])").first
    address = other.get_attribute("href")
    other.tap()
    expect(drawer).to_be_hidden()
    expect(page.get_by_role("alertdialog", name="Leave this conversation?")).to_be_visible()
    page.get_by_role("link", name="Leave and lose it").tap()

    expect(page).to_have_url(re.compile(f"{re.escape(str(address))}$"))
    expect(page.locator(".message")).to_have_count(0)

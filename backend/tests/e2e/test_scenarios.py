"""The four journeys of PAPER-17, in a real browser, against the real application and a fake language model."""

from playwright.sync_api import expect

from tests.e2e import book_file
from tests.e2e.conftest import Journey
from tests.e2e.fake_llm import FIRST_PIECE, REPLY


def test_a_provider_that_refuses_is_not_saved_then_the_same_one_that_works_is_connected_and_its_models_chosen(
    journey: Journey,
) -> None:
    page, llm = journey.page, journey.llm
    page.goto("/settings")
    page.get_by_role("link", name="Other", exact=True).click()

    # The provider refuses the key when asked for its models: nothing is saved, and the form says why, with what was typed.
    llm.refuse_everything = True
    page.locator("#add-name").fill("My server")
    page.locator("#add-url").fill(llm.base_url)
    page.locator("#add-key").fill("wrong-key-not-a-secret")
    page.get_by_role("button", name="Connect and see the models").click()
    expect(page.get_by_text("The key was refused (HTTP 401)")).to_be_visible()
    expect(page.get_by_text("Who does what")).to_have_count(0)
    expect(page.locator("#add-name")).to_have_value("My server")
    expect(page.locator("#add-key")).to_have_value("")

    # The provider works now: the same form, with the key typed again, leads to its models.
    llm.refuse_everything = False
    page.locator("#add-key").fill("right-key-not-a-secret")
    page.get_by_role("button", name="Connect and see the models").click()
    expect(page.locator("#model-results .model")).to_have_count(2)
    page.get_by_role("button", name="Keep fake-model").click()
    expect(page.get_by_text("fake-model was kept. It now does: book analysis, chat.")).to_be_visible()
    page.get_by_role("button", name="Keep other-model").click()
    expect(page.locator("#model-done")).to_contain_text("2 models kept")

    # The key is never shown again, in the page or in its source.
    assert "right-key-not-a-secret" not in page.content()
    page.get_by_role("link", name="Done", exact=True).click()

    # Another model is chosen for the chat, and the choice is kept after a reload.
    chat = page.locator(".role[data-use=chat]")
    chat.locator("summary").click()
    chat.locator(".option", has_text="other-model").click()
    expect(page.get_by_text("Chat: other-model was chosen.")).to_be_visible()
    page.reload()
    expect(chat.locator(".role__model")).to_contain_text("other-model")
    expect(page.locator(".role[data-use=analysis] .role__model")).to_contain_text("fake-model")
    expect(page.get_by_text("No model: this is off")).to_have_count(0)
    assert "right-key-not-a-secret" not in page.content()


def test_an_epub_is_analyzed_the_library_shows_it_running_then_the_characters_appear(journey: Journey) -> None:
    page, llm = journey.page, journey.llm
    journey.add_the_fake_model()
    llm.hold_the_analysis()

    journey.send_the_test_book()

    # While the model has not answered, the library says the analysis is running, with its progress.
    page.goto("/")
    row = page.locator(".books__item", has_text=book_file.TITLE)
    expect(row).to_be_visible()
    expect(row.locator(".status")).to_have_text("Analysis in progress")
    expect(row.locator("progress")).to_be_visible()

    # The model answers: the list changes by itself, with no reload.
    llm.release()
    expect(row.locator(".status")).to_have_text("Analyzed")

    # The page of the book shows the summary and the characters, with the spoiler warning.
    row.get_by_role("link", name=book_file.TITLE).first.click()
    expect(page.get_by_text("A lonely island at the end of the nineteenth century")).to_be_visible()
    expect(page.get_by_text("Characters know the whole book")).to_be_visible()
    expect(page.get_by_role("heading", name="Marguerite Voss")).to_be_visible()
    expect(page.get_by_role("heading", name="Captain Alder")).to_be_visible()


def _analyzed_book_in_chat(journey: Journey) -> None:
    journey.add_the_fake_model()
    journey.send_the_test_book()
    expect(journey.page.get_by_role("heading", name="Marguerite Voss")).to_be_visible()
    journey.open_the_chat_of_the_first_character()


def test_the_reply_arrives_piece_by_piece_then_the_full_reply_and_the_model_plays_the_character(journey: Journey) -> None:
    page, llm = journey.page, journey.llm
    _analyzed_book_in_chat(journey)

    # The model sends the first piece and waits: the page shows a reply that is not finished.
    llm.hold_the_chat_after_the_first_piece()
    journey.say("Hello, who are you?")
    log = page.locator("#chat-log")
    expect(log).to_contain_text("Hello, who are you?")
    expect(log).to_contain_text(FIRST_PIECE.strip())
    expect(log).not_to_contain_text("Sit by the fire")

    # The model finishes: the whole reply is there.
    llm.release()
    expect(log).to_contain_text(REPLY)

    # The model was given the profile of the character and the conversation, and the story of the book, scene by scene.
    body = llm.last_chat_body()
    assert "Marguerite Voss" in body
    assert "Hello, who are you?" in body
    assert "Scene 1. A storm rises over the island" in body


def test_when_the_model_refuses_the_error_is_shown_in_the_window_and_the_message_goes_back_into_the_field(
    journey: Journey,
) -> None:
    page = journey.page
    _analyzed_book_in_chat(journey)

    journey.llm.refuse_the_chat = True
    journey.say("Anyone there?")

    expect(page.locator("#chat-error")).to_be_visible()
    expect(page.locator("#chat-error-text")).to_contain_text("The provider refused the request")
    expect(page.locator("#chat-message")).to_have_value("Anyone there?")


def test_a_book_added_and_indexed_has_its_character_answer_with_passages_of_the_book(journey: Journey) -> None:
    """PAPER-86: with a model for vectorization, a book is indexed by its analysis and the chat gives the passages found."""
    page = journey.page
    journey.add_the_fake_model()
    page.goto("/settings")
    vectorization = page.locator(".role[data-use=embedding]")
    vectorization.locator("summary").click()
    vectorization.locator(".option").click()
    expect(page.get_by_text("Vectorization: fake-model was chosen.")).to_be_visible()

    journey.send_the_test_book()

    # The page of the book follows the analysis, then says the book is indexed.
    expect(page.get_by_text("Indexed:")).to_be_visible()
    journey.open_the_chat_of_the_first_character()
    journey.say("What happened during the storm?")
    expect(page.locator("#chat-log")).to_contain_text(REPLY)

    body = journey.llm.last_chat_body()
    assert "Here are passages of the book" in body
    assert "Here is the story of the book" not in body
    expect(page.locator(".message__note")).to_have_count(0)


def test_an_example_opens_without_analysis_and_you_can_chat_with_its_characters(journey: Journey) -> None:
    page = journey.page
    journey.add_the_fake_model()

    page.goto("/examples")
    expect(page.get_by_role("link", name="Le Malade imaginaire", exact=True)).to_be_visible()
    page.get_by_role("link", name="Le Malade imaginaire").first.click()

    # It is read only: it is marked as an example, and says so.
    expect(page.get_by_text("This book is an example, and is read only")).to_be_visible()
    journey.open_the_chat_of_the_first_character()

    journey.say("Bonjour !")
    expect(page.locator("#chat-log")).to_contain_text(REPLY)
    assert "Le Malade imaginaire" in journey.llm.last_chat_body()

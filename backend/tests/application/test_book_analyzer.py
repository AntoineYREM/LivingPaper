"""The analysis of a book with a simulated model: the notes of each part, the merge, one profile per character, the summary, the
story and the plot; what is kept between the steps; and what happens when the model fails or refuses (BookAnalyzerTests and
StoryAnalysisTests in .NET)."""

import asyncio
import contextlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from livingpaper.application.analysis_options import AnalysisFailure, AnalysisOptions
from livingpaper.application.book_analyzer import BookAnalyzer
from livingpaper.application.book_indexer import BookIndexer
from livingpaper.application.chat_models import ChatFailureKind, ChatProviderError
from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    IndexFailure,
    PassageIndexProblem,
    PassageScene,
    StoredPassage,
)
from livingpaper.application.prompts import PromptFileError, PromptKeys
from livingpaper.application.scenery_chooser import needs_scenery
from livingpaper.application.settings import SettingsFileError
from livingpaper.domain.book import Book, BookId, BookStatus
from livingpaper.domain.limits import CharacterLimits
from tests.analysis_fakes import (
    EMBEDDING,
    ChosenModel,
    FakeEmbeddings,
    KeyedPrompts,
    ManualClock,
    MemoryBooks,
    MemoryPassageIndex,
    MemoryTexts,
    ModelCall,
    ScriptedModels,
    default_reply,
    merge_reply,
    note,
    part_reply,
    part_reply_without_scenes,
    scene,
)

START = datetime(2026, 11, 11, 20, 0, tzinfo=UTC)
THREE_PAGES = "Page one text.\fPage two text.\fPage three text."


def filtered() -> ChatProviderError:
    return ChatProviderError(ChatFailureKind.CONTENT_FILTERED, "filtered")


def down(status: int = 500) -> ChatProviderError:
    return ChatProviderError(ChatFailureKind.HTTP, "down", status)


def words(count: int) -> str:
    return " ".join(["fact"] * count)


class Bench:
    def __init__(self) -> None:
        self.books = MemoryBooks()
        self.texts = MemoryTexts()
        self.settings = ChosenModel()
        self.model = ScriptedModels()
        self.prompts = KeyedPrompts()
        self.clock = ManualClock(START)
        self.checkpointer = InMemorySaver()
        self.options = AnalysisOptions(pages_per_part=1, heartbeat_every=timedelta(hours=1))

    def analyzer(self) -> BookAnalyzer:
        return BookAnalyzer(
            self.books, self.texts, self.settings, self.model, self.prompts, self.checkpointer, self.options, self.clock
        )

    def waiting_book(self, text: str = THREE_PAGES, title: str = "The Lighthouse") -> Book:
        book = Book(BookId.new(), title, "lighthouse.pdf", START)
        self.books.books[book.id] = book
        self.texts.save(book.id, text)
        return book

    def run(self, book: Book) -> AnalysisFailure | None:
        return asyncio.run(self.analyzer().analyze(book.id))

    def retry(self, book: Book) -> AnalysisFailure | None:
        self.model.handler = default_reply
        book.status = BookStatus.WAITING
        # The analysis writes copies of the book, as a real file would hold: the book of the test is the one given back to it.
        self.books.books[book.id] = book
        return self.run(book)

    def answer(self, step: str, reply: str) -> None:
        self.model.handler = lambda call, number: reply if call.step == step else default_reply(call, number)

    def parts_answer(self, reply: str) -> None:
        self.model.handler = lambda call, number: reply if call.is_part else default_reply(call, number)

    def fail_when(self, condition: Callable[[ModelCall], bool], error: Exception) -> None:
        def handler(call: ModelCall, number: int) -> str:
            if condition(call):
                raise error
            return default_reply(call, number)

        self.model.handler = handler

    def calls(self, step: str) -> list[ModelCall]:
        return [call for call in self.model.calls if call.step == step]


@pytest.fixture
def bench() -> Bench:
    return Bench()


# ---- Nominal ----


def test_an_analysis_reads_every_part_merges_writes_a_profile_per_character_a_summary_a_story_and_a_plot(bench: Bench) -> None:
    book = bench.waiting_book()

    assert bench.run(book) is None

    assert book.status == BookStatus.DONE
    assert [(character.position, character.name) for character in book.characters] == [(1, "Argan"), (2, "Toinette")]
    assert book.characters[0].short_description == "Argan is in the story."
    assert book.characters[0].chat_profile == "I am Argan. My profile."
    assert book.summary == "France, 1673. A satirical comedy."
    assert book.story_summary == "Scene 1. A scene happens. Present: Argan, Toinette."
    assert not book.story_summary_partial
    assert book.plot_summary == "The plot, in short."
    assert (book.provider_name, book.model, book.error_code) == ("OpenAI", "gpt-5-nano", None)
    counts = [bench.model.calls_of(step) for step in ("analysis.readPart", "analysis.mergeCharacters")]
    counts += [bench.model.calls_of(step) for step in ("analysis.characterProfile", "analysis.bookSummary")]
    counts += [bench.model.calls_of(step) for step in ("analysis.storySummary", "analysis.plotSummary")]
    assert counts == [3, 1, 2, 1, 1, 1]
    assert bench.model.retries == [True]


def test_each_part_is_sent_as_the_user_message_with_the_title_in_the_prompt(bench: Bench) -> None:
    bench.run(bench.waiting_book(title="Le Malade imaginaire"))

    parts = [call for call in bench.model.calls if call.is_part]
    assert sorted(call.user for call in parts) == ["Page one text.", "Page three text.", "Page two text."]
    assert all("bookTitle=Le Malade imaginaire" in call.system for call in parts)


def test_the_merge_receives_the_notes_of_every_part_and_the_maximum_number_of_characters(bench: Bench) -> None:
    bench.run(bench.waiting_book())

    [merge] = bench.calls("analysis.mergeCharacters")
    assert "maxCharacters=10" in merge.system
    assert len(json.loads(merge.user)["parts"]) == 3
    assert "personality of Argan" in merge.user


def test_each_profile_is_asked_with_the_name_and_the_short_description_of_the_character(bench: Bench) -> None:
    bench.run(bench.waiting_book())

    [profile] = [call for call in bench.calls("analysis.characterProfile") if "characterName=Toinette" in call.system]
    assert "shortDescription=Toinette is in the story." in profile.system
    assert "personality of Toinette" in profile.user


def test_the_progress_the_tokens_and_the_duration_are_recorded(bench: Bench) -> None:
    book = bench.waiting_book()

    def slow(call: ModelCall, number: int) -> str:
        bench.clock.advance(timedelta(seconds=10))
        return default_reply(call, number)

    bench.model.handler = slow

    bench.run(book)

    assert (book.parts_done, book.parts_total, book.profiles_done, book.profiles_total) == (3, 3, 2, 2)
    calls = len(bench.model.calls)
    assert calls == 11
    assert (book.input_tokens, book.cached_input_tokens, book.output_tokens) == (100 * calls, 20 * calls, 50 * calls)
    assert book.started_at is not None and book.finished_at is not None
    assert book.finished_at - book.started_at > timedelta(seconds=10)
    assert book.updated_at == book.finished_at
    assert (book.story_try, book.story_tries, book.story_written) == (0, 0, False)


def test_after_a_success_the_steps_and_the_text_of_the_book_are_deleted(bench: Bench) -> None:
    book = bench.waiting_book()

    bench.run(book)

    assert bench.checkpointer.get_tuple({"configurable": {"thread_id": str(book.id)}}) is None
    assert book.id not in bench.texts.texts


def test_a_book_that_is_not_waiting_is_left_alone(bench: Bench) -> None:
    done = bench.waiting_book()
    done.status = BookStatus.DONE

    assert bench.run(done) is None
    assert asyncio.run(bench.analyzer().analyze(BookId.new())) is None
    assert bench.model.calls == []


# ---- What the model writes ----


def test_a_duplicate_name_comes_once_the_most_important_first_and_no_more_than_the_maximum(bench: Bench) -> None:
    book = bench.waiting_book()
    names = ["Argan", "argan ", "Toinette", "Béline", "Cléante", "Angélique", "Béralde", "Diafoirus", "Thomas", "Purgon"]
    bench.answer("analysis.mergeCharacters", merge_reply(*names, "Fleurant", "Louison"))

    bench.run(book)

    assert len(book.characters) == 10
    assert len({character.name.upper() for character in book.characters}) == 10
    assert [character.name for character in book.characters[:2]] == ["Argan", "Toinette"]


def test_the_texts_are_cut_at_their_limit_on_a_whole_word(bench: Bench) -> None:
    book = bench.waiting_book()
    long_name = " ".join(["Name"] * 60)
    long_text = " ".join(["word"] * 1200)
    replies = {
        "analysis.mergeCharacters": json.dumps({"characters": [{"name": long_name, "shortDescription": long_text}]}),
        "analysis.characterProfile": long_text,
        "analysis.bookSummary": long_text,
    }
    bench.model.handler = lambda call, number: replies.get(call.step) or default_reply(call, number)

    bench.run(book)

    [character] = book.characters
    assert len(character.name) <= CharacterLimits.NAME
    assert len(character.short_description) <= CharacterLimits.SHORT_DESCRIPTION
    assert len(character.chat_profile) <= CharacterLimits.CHAT_PROFILE
    assert book.summary is not None and len(book.summary) <= CharacterLimits.SUMMARY
    assert character.short_description.endswith("word")
    assert book.find_limit_violations() == []


def test_the_json_may_be_wrapped_in_fences_or_a_sentence(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.parts_answer("Here are the notes:\n```json\n" + part_reply("Argan") + "\n```\nHope this helps.")

    assert bench.run(book) is None


def test_a_part_with_no_character_is_fine(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.model.handler = lambda call, number: (
        '{"characters":[]}' if call.is_part and call.user.startswith("Page two") else default_reply(call, number)
    )

    assert bench.run(book) is None


def test_the_notes_of_a_very_long_book_are_shrunk_so_they_fit_the_model_context(bench: Bench) -> None:
    bench.options = replace(bench.options, max_notes_letters=6000)
    book = bench.waiting_book("\f".join(f"Page {page} text." for page in range(1, 13)))
    bench.parts_answer(part_reply(*(f"Person {index}" for index in range(1, 16))))

    bench.run(book)

    assert len(bench.calls("analysis.mergeCharacters")[0].user) <= 6000
    assert all(len(call.user) <= 6000 for call in bench.calls("analysis.bookSummary"))
    assert all(len(call.user) <= 6000 for call in bench.calls("analysis.storySummary"))


# ---- A reply that cannot be read ----


def test_a_reply_that_cannot_be_read_is_asked_again_then_the_analysis_stops_with_a_clear_error(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.parts_answer("I could not do it, sorry. {broken")

    assert bench.run(book) == AnalysisFailure.INVALID_REPLY

    assert (book.status, book.error_code) == (BookStatus.FAILED, "InvalidReply")
    assert book.error_detail is not None and "broken" not in book.error_detail
    assert book.characters == []
    assert bench.model.calls_of("analysis.readPart") <= 3 * 3  # Each part: the first try and two more.


def test_a_reply_that_breaks_once_is_asked_again_and_the_analysis_goes_on(bench: Bench) -> None:
    book = bench.waiting_book("One page only.")
    bench.model.handler = lambda call, number: "not json at all" if call.is_part and number == 1 else default_reply(call, number)

    assert bench.run(book) is None
    assert bench.model.calls_of("analysis.readPart") == 2


@pytest.mark.parametrize("reply", ['{"people":[]}', '{"characters":"Argan"}', "[]"])
def test_a_json_of_the_wrong_shape_is_an_unreadable_reply_never_an_empty_result_in_disguise(bench: Bench, reply: str) -> None:
    book = bench.waiting_book("One page only.")
    bench.parts_answer(reply)

    assert bench.run(book) == AnalysisFailure.INVALID_REPLY


def test_an_empty_profile_is_asked_again_then_refused(bench: Bench) -> None:
    book = bench.waiting_book("One page only.")
    bench.answer("analysis.characterProfile", "   ")

    assert bench.run(book) == AnalysisFailure.INVALID_REPLY


def test_a_merge_with_no_character_stops_the_analysis_no_card_is_invented(bench: Bench) -> None:
    book = bench.waiting_book("One page only.")
    bench.answer("analysis.mergeCharacters", '{"characters":[]}')

    assert bench.run(book) == AnalysisFailure.NO_CHARACTERS
    assert book.status == BookStatus.FAILED


# ---- Resuming ----


def test_after_a_failure_retrying_resumes_at_the_step_that_failed_without_redoing_the_others(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.fail_when(lambda call: call.step == "analysis.mergeCharacters", down(503))
    assert bench.run(book) == AnalysisFailure.MODEL_UNREACHABLE
    assert (book.status, book.parts_done) == (BookStatus.FAILED, 3)
    # The tokens of a try that failed were spent all the same: they are counted.
    assert book.input_tokens == 100 * 4

    assert bench.retry(book) is None

    assert bench.model.calls_of("analysis.readPart") == 3  # Not read again.
    assert bench.model.calls_of("analysis.mergeCharacters") == 2
    assert (book.status, book.error_code, book.parts_done) == (BookStatus.DONE, None, 3)
    assert book.input_tokens == 100 * len(bench.model.calls)


def test_a_retry_with_another_cut_of_the_book_starts_over(bench: Bench) -> None:
    # Cut in three parts of one page, the analysis stops on the third; then two pages a part give two parts.
    book = bench.waiting_book()
    bench.options = replace(bench.options, max_parallel_calls=1)
    bench.fail_when(lambda call: call.is_part and "Page three" in call.user, down())
    assert bench.run(book) == AnalysisFailure.MODEL_UNREACHABLE
    bench.model.calls.clear()
    bench.options = replace(bench.options, pages_per_part=2)

    assert bench.retry(book) is None

    assert bench.model.calls_of("analysis.readPart") == 2
    assert (book.status, book.parts_total, book.parts_done) == (BookStatus.DONE, 2, 2)


def test_the_steps_that_succeeded_beside_a_failed_one_are_kept(bench: Bench) -> None:
    book = bench.waiting_book()

    async def summary_fails(call: ModelCall, number: int) -> str:
        if call.step == "analysis.bookSummary":
            await asyncio.sleep(0.1)  # The profiles and the story, asked at the same time, are done by then.
            raise down()
        return default_reply(call, number)

    bench.model.handler = summary_fails
    assert bench.run(book) == AnalysisFailure.MODEL_UNREACHABLE
    assert book.story_written is False

    assert bench.retry(book) is None

    counts = [bench.model.calls_of(step) for step in ("analysis.characterProfile", "analysis.storySummary")]
    assert counts == [2, 1]
    assert bench.model.calls_of("analysis.bookSummary") == 2
    assert (book.status, book.story_summary, book.profiles_done) == (
        BookStatus.DONE,
        default_reply(ModelCall("analysis.storySummary", "", ""), 1),
        2,
    )


def test_a_failure_in_a_profile_resumes_at_that_profile(bench: Bench) -> None:
    bench.options = replace(bench.options, max_parallel_calls=1)  # One at a time, so Argan is done when Toinette fails.
    book = bench.waiting_book()
    bench.fail_when(lambda call: call.step == "analysis.characterProfile" and "characterName=Toinette" in call.system, down())
    assert bench.run(book) == AnalysisFailure.MODEL_UNREACHABLE

    bench.retry(book)

    argan = [call for call in bench.calls("analysis.characterProfile") if "characterName=Argan" in call.system]
    assert len(argan) == 1
    assert (len(book.characters), book.status, book.profiles_done) == (2, BookStatus.DONE, 2)


def test_a_retry_shows_the_progress_already_done_from_the_first_part_on(bench: Bench) -> None:
    bench.options = replace(
        bench.options, max_parallel_calls=1
    )  # One at a time: the first two parts are done when the third fails.
    book = bench.waiting_book()
    bench.fail_when(lambda call: call.is_part and call.user.startswith("Page three"), down())
    bench.run(book)
    assert book.parts_done == 2
    seen: list[int] = []

    def watch(call: ModelCall, number: int) -> str:
        seen.append(book.parts_done)
        return default_reply(call, number)

    book.status = BookStatus.WAITING
    bench.books.books[book.id] = book
    bench.model.handler = watch
    bench.run(book)

    assert seen[0] == 2
    assert len([call for call in bench.model.calls if call.is_part and call.user.startswith("Page one")]) == 1
    assert book.parts_done == 3


def test_an_analysis_started_again_from_the_start_forgets_what_a_finished_one_left(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.run(book)
    bench.texts.save(book.id, THREE_PAGES)

    book.status = BookStatus.WAITING
    bench.books.books[book.id] = book
    assert bench.run(book) is None

    assert bench.model.calls_of("analysis.readPart") == 6


# ---- Failures of the model ----


@pytest.mark.parametrize(
    ("kind", "status", "expected", "detail"),
    [
        (ChatFailureKind.UNREACHABLE, None, AnalysisFailure.MODEL_UNREACHABLE, "Unreachable"),
        (ChatFailureKind.TIMED_OUT, None, AnalysisFailure.MODEL_UNREACHABLE, "TimedOut"),
        (ChatFailureKind.HTTP, 503, AnalysisFailure.MODEL_UNREACHABLE, "HTTP 503"),
        (ChatFailureKind.HTTP, 429, AnalysisFailure.MODEL_UNREACHABLE, "HTTP 429"),
        (ChatFailureKind.HTTP, 401, AnalysisFailure.MODEL_REFUSED, "HTTP 401"),
        (ChatFailureKind.HTTP, 404, AnalysisFailure.MODEL_REFUSED, "HTTP 404"),
        (ChatFailureKind.INVALID_RESPONSE, None, AnalysisFailure.INVALID_REPLY, "InvalidResponse"),
        (ChatFailureKind.EMPTY_REPLY, None, AnalysisFailure.INVALID_REPLY, "EmptyReply"),
        (ChatFailureKind.REPLY_TOO_LONG, None, AnalysisFailure.REPLY_TOO_LONG, "ReplyTooLong"),
    ],
)
def test_a_failure_of_the_model_stops_the_analysis_with_its_code_and_a_short_detail(
    bench: Bench, kind: ChatFailureKind, status: int | None, expected: AnalysisFailure, detail: str
) -> None:
    book = bench.waiting_book()
    bench.fail_when(lambda call: True, ChatProviderError(kind, "the message of the client", status))

    assert bench.run(book) == expected

    assert (book.status, book.error_code, book.error_detail, book.finished_at) == (BookStatus.FAILED, str(expected), detail, None)


def test_a_definitive_refusal_is_not_asked_again(bench: Bench) -> None:
    book = bench.waiting_book("One page only.")
    bench.fail_when(lambda call: True, down(401))

    bench.run(book)

    assert len(bench.model.calls) == 1


def test_with_no_model_chosen_the_analysis_fails_asking_to_choose_one(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.settings.provider = None

    assert bench.run(book) == AnalysisFailure.NO_MODEL
    assert book.status == BookStatus.FAILED
    assert bench.model.calls == []


def test_a_settings_file_that_cannot_be_read_is_no_model(bench: Bench) -> None:
    book = bench.waiting_book()

    def broken() -> None:
        raise SettingsFileError("settings.json", "broken")

    bench.settings.analysis_provider = broken  # type: ignore[method-assign]

    assert bench.run(book) == AnalysisFailure.NO_MODEL
    assert book.error_detail == "settings.json"


def test_when_the_text_of_the_book_is_gone_the_analysis_fails_asking_to_send_it_again(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.texts.delete(book.id)

    assert bench.run(book) == AnalysisFailure.TEXT_MISSING


def test_an_unusable_prompts_file_stops_the_analysis_with_what_to_fix(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.prompts.failure = PromptFileError("prompts.json", PromptKeys.READ_PART, "the prompt is empty")

    assert bench.run(book) == AnalysisFailure.PROMPT_FILE

    assert book.error_detail == "prompts.json, prompt 'analysis.readPart': the prompt is empty"
    assert bench.model.calls == []


def test_an_unexpected_error_is_a_failure_of_the_book_never_a_stuck_one_and_its_message_is_not_kept(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.fail_when(lambda call: True, RuntimeError("secret text of the book"))

    assert bench.run(book) == AnalysisFailure.UNEXPECTED

    assert (book.status, book.error_detail) == (BookStatus.FAILED, "RuntimeError")


def test_the_key_never_reaches_the_book_or_its_error(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.fail_when(lambda call: True, ChatProviderError(ChatFailureKind.HTTP, "refused sk-secret-key-123", 401))

    bench.run(book)

    assert "sk-secret-key-123" not in f"{book.error_code} {book.error_detail} {book.provider_name} {book.model}"


# ---- The content filter ----


def test_a_part_refused_by_the_filter_is_read_again_with_simple_notes_which_have_no_scenes(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.fail_when(lambda call: call.step == "analysis.readPart" and call.user.startswith("Page two"), filtered())

    assert bench.run(book) is None

    assert [call.user for call in bench.calls("analysis.readPartSimple")] == ["Page two text."]
    assert (book.parts_skipped, book.status, book.story_summary_partial) == (0, BookStatus.DONE, True)
    assert '"part":2' not in bench.calls("analysis.storySummary")[0].user


def test_a_part_refused_even_with_simple_notes_is_left_out_and_the_book_says_so(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.fail_when(lambda call: call.is_part and call.user.startswith("Page two"), filtered())

    assert bench.run(book) is None

    assert (book.parts_skipped, book.status, book.story_summary_partial) == (1, BookStatus.DONE, True)
    assert book.characters != []


def test_a_part_left_out_stays_left_out_when_the_analysis_is_retried(bench: Bench) -> None:
    book = bench.waiting_book()

    def handler(call: ModelCall, number: int) -> str:
        if call.is_part and call.user.startswith("Page two"):
            raise filtered()
        if call.step == "analysis.mergeCharacters":
            raise down()
        return default_reply(call, number)

    bench.model.handler = handler
    bench.run(book)

    bench.retry(book)

    assert len([call for call in bench.model.calls if call.is_part and call.user.startswith("Page two")]) == 2
    assert book.parts_skipped == 1


@pytest.mark.parametrize(
    "step", ["analysis.mergeCharacters", "analysis.characterProfile", "analysis.bookSummary", "analysis.storySummary"]
)
def test_a_filter_that_refuses_a_later_step_stops_the_analysis(bench: Bench, step: str) -> None:
    book = bench.waiting_book("One page only.")
    bench.fail_when(lambda call: call.step == step, filtered())

    assert bench.run(book) == AnalysisFailure.CONTENT_FILTERED


def test_a_plot_refused_by_the_filter_is_left_out(bench: Bench) -> None:
    book = bench.waiting_book("One page only.")
    bench.fail_when(lambda call: call.step == "analysis.plotSummary", filtered())

    assert bench.run(book) is None
    assert (book.status, book.plot_summary) == (BookStatus.DONE, None)


# ---- The scenery (PAPER-172) ----


def test_the_analysis_ends_with_the_pictures_and_the_first_words(bench: Bench) -> None:
    book = bench.waiting_book()

    assert bench.run(book) is None

    assert book.scenery is not None
    assert (book.scenery.landscape.subject, book.scenery.landscape.year) == ("phare", 1673)
    assert [look.palette for look in book.scenery.looks.values()] == ["rose", "prairie"]
    assert book.scenery.looks[2].words["en"].opening == ("Hello from 2.", "And you?")
    for step in ("book.scenery", "book.firstWords"):
        [call] = bench.calls(step)
        told = json.loads(call.user)
        assert (told["title"], told["plot"]) == ("The Lighthouse", "The plot, in short.")
        assert [item["name"] for item in told["characters"]] == ["Argan", "Toinette"]


@pytest.mark.parametrize("error", [filtered(), down(), down(401), RuntimeError("bug")])
def test_pictures_that_fail_never_fail_the_analysis(bench: Bench, error: Exception) -> None:
    book = bench.waiting_book()
    bench.fail_when(lambda call: call.step.startswith("book."), error)

    assert bench.run(book) is None
    assert (book.status, book.scenery, book.plot_summary) == (BookStatus.DONE, None, "The plot, in short.")


def test_pictures_are_asked_twice_when_the_reply_cannot_be_read(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.model.handler = lambda call, number: (
        "I would rather not." if call.step == "book.scenery" and number == 1 else default_reply(call, number)
    )

    assert bench.run(book) is None
    assert book.scenery is not None and bench.model.calls_of("book.scenery") == 2


def test_without_the_first_words_the_pictures_are_kept(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.answer("book.firstWords", "no json")

    assert bench.run(book) is None
    assert book.scenery is not None and book.scenery.looks[1].palette == "rose" and not book.scenery.looks[1].words
    assert needs_scenery(book)


# ---- Several calls at once ----


def test_no_more_calls_at_once_than_the_limit_and_several_when_it_allows(bench: Bench) -> None:
    book = bench.waiting_book("\f".join(f"Page {page} text." for page in range(1, 10)))
    bench.model.delay = 0.04
    bench.options = replace(bench.options, max_parallel_calls=3)

    bench.run(book)

    assert bench.model.max_running == 3


def test_with_a_limit_of_one_the_calls_follow_each_other(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.model.delay = 0.02
    bench.options = replace(bench.options, max_parallel_calls=1)

    bench.run(book)

    assert bench.model.max_running == 1


def test_when_one_part_fails_the_others_stop_at_once_and_the_failure_reported_is_the_real_one(bench: Bench) -> None:
    book = bench.waiting_book("\f".join(f"Page {page} text." for page in range(1, 10)))

    async def handler(call: ModelCall, number: int) -> str:
        if call.is_part and call.user.startswith("Page 1 "):
            raise down(401)
        await asyncio.sleep(0.15)
        return default_reply(call, number)

    bench.model.handler = handler

    assert bench.run(book) == AnalysisFailure.MODEL_REFUSED

    assert bench.model.calls_of("analysis.readPart") <= 3  # Only the first three were started.
    assert bench.model.calls_of("analysis.mergeCharacters") == 0


# ---- Stopping ----


def test_when_the_application_stops_the_analysis_stops_at_once_and_the_book_is_not_marked_failed(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.model.delay = 30

    async def stop() -> None:
        run = asyncio.create_task(bench.analyzer().analyze(book.id))
        await asyncio.sleep(0.1)
        run.cancel()
        with pytest.raises(asyncio.CancelledError):
            await run

    asyncio.run(stop())

    assert book.status == BookStatus.RUNNING  # Found interrupted at the next start, and retried.


def test_a_running_analysis_writes_its_progress_even_during_a_long_call(bench: Bench) -> None:
    bench.options = replace(bench.options, heartbeat_every=timedelta(milliseconds=25))
    book = bench.waiting_book("One page only.")
    bench.model.delay = 0.4
    bench.run(book)
    with_heartbeat = bench.books.saves

    quiet = Bench()
    quiet.model.delay = 0.4
    quiet.run(quiet.waiting_book("One page only."))

    assert with_heartbeat > quiet.books.saves + 8


# ---- The story ----


def test_the_story_is_written_once_from_the_scenes_of_every_part_in_order(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.model.handler = lambda call, number: (
        '{"characters":[' + note("Argan") + '],"scenes":[' + scene("Scene of " + call.user, "Argan", "Toinette") + "]}"
        if call.is_part
        else default_reply(call, number)
    )

    bench.run(book)

    [story] = bench.calls("analysis.storySummary")
    assert story.user.index("Scene of Page one") < story.user.index("Scene of Page two") < story.user.index("Scene of Page three")
    assert '"present":["Argan","Toinette"]' in story.user
    assert "bookTitle=The Lighthouse" in story.system
    assert "maxWords=800" in story.system
    assert "maxWords" not in bench.calls("analysis.characterProfile")[0].system


def test_a_long_book_gets_a_longer_story_up_to_the_maximum(bench: Bench) -> None:
    bench.options = replace(bench.options, pages_per_part=50)
    bench.run(bench.waiting_book("\f".join("a" * 3000 for _ in range(500))))

    assert "maxWords=3000" in bench.calls("analysis.storySummary")[0].system


def test_a_story_too_long_for_the_book_is_shortened_and_still_tells_how_the_book_ends(bench: Bench) -> None:
    ending = "Scene 301. Argan dies. Present: Argan."
    told = "Argan complains about his health and calls for Toinette once more. Present: Argan, Toinette."
    scenes = [f"Scene {n}. {told}" for n in range(1, 301)]
    bench.answer("analysis.storySummary", "\n\n".join([*scenes, ending]))
    book = bench.waiting_book()

    bench.run(book)

    assert book.story_summary is not None and len(book.story_summary) <= CharacterLimits.STORY_SUMMARY
    assert book.story_summary.startswith("Scene 1.") and book.story_summary.endswith(ending)
    assert book.find_limit_violations() == []
    assert bench.calls("analysis.plotSummary")[0].user.endswith(ending)  # The plot is told from the whole story.


def test_a_part_without_scenes_leaves_a_hole_and_the_story_says_it_is_partial(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.model.handler = lambda call, number: (
        part_reply_without_scenes("Argan") if call.is_part and call.user.startswith("Page two") else default_reply(call, number)
    )

    bench.run(book)

    assert (book.status, book.story_summary_partial) == (BookStatus.DONE, True)
    assert book.story_summary is not None
    assert '"part":2' not in bench.calls("analysis.storySummary")[0].user


def test_when_no_part_gives_a_scene_there_is_no_story_no_plot_and_the_book_is_still_analyzed(bench: Bench) -> None:
    book = bench.waiting_book()
    bench.parts_answer(part_reply_without_scenes("Argan"))

    bench.run(book)

    assert (book.status, book.story_summary, book.plot_summary, book.story_summary_partial) == (BookStatus.DONE, None, None, True)
    assert book.characters != []
    assert bench.model.calls_of("analysis.storySummary") == bench.model.calls_of("analysis.plotSummary") == 0


@pytest.mark.parametrize(
    "reply",
    [
        '{"characters":[],"scenes":"none"}',
        '{"characters":[],"scenes":[1,"two",null]}',
        '{"characters":[],"scenes":[{"summary":"   ","present":[]}]}',
    ],
)
def test_scenes_of_the_wrong_shape_are_holes_not_errors(bench: Bench, reply: str) -> None:
    book = bench.waiting_book("One page only.")
    bench.model.handler = lambda call, number: (
        reply
        if call.is_part
        else merge_reply("Argan")
        if call.step == "analysis.mergeCharacters"
        else default_reply(call, number)
    )

    bench.run(book)

    assert (book.status, book.story_summary, book.story_summary_partial) == (BookStatus.DONE, None, True)


def test_the_scenes_are_limited_and_the_names_present_cut_kept_once_and_limited(bench: Bench) -> None:
    present = [f"Person {index}" for index in range(1, 41)] + ["person 1"]
    scenes = ",".join(json.dumps({"summary": f"scene {index}", "present": present}) for index in range(1, 61))
    bench.parts_answer('{"characters":[' + note("Argan") + '],"scenes":[' + scenes + "]}")

    bench.run(bench.waiting_book("One page only."))

    story = bench.calls("analysis.storySummary")[0].user
    assert len(re.findall('"summary"', story)) == 40
    assert "Person 15" in story and "Person 16" not in story


def test_a_story_within_the_budget_is_asked_once(bench: Bench) -> None:
    bench.answer("analysis.storySummary", words(850))  # 10 % over 800 is tolerated.
    book = bench.waiting_book()

    bench.run(book)

    assert bench.model.calls_of("analysis.storySummary") == 1
    assert book.story_summary is not None and len(book.story_summary.split()) == 850


def test_a_story_over_the_budget_is_asked_again_with_a_tighter_limit_and_the_shorter_one_is_kept(bench: Bench) -> None:
    bench.model.handler = lambda call, number: (
        words(2000 if number == 1 else 700) if call.step == "analysis.storySummary" else default_reply(call, number)
    )
    book = bench.waiting_book()

    bench.run(book)

    assert [call.system.split(" ")[-1] for call in bench.calls("analysis.storySummary")] == ["maxWords=800", "maxWords=640"]
    assert book.story_summary is not None and len(book.story_summary.split()) == 700


def test_a_model_that_never_obeys_the_limit_is_asked_three_times_and_its_shortest_story_is_kept(bench: Bench) -> None:
    lengths = {1: 3000, 2: 2000}
    bench.model.handler = lambda call, number: (
        words(lengths.get(number, 2500)) if call.step == "analysis.storySummary" else default_reply(call, number)
    )
    book = bench.waiting_book()

    bench.run(book)

    asked = [call.system.split(" ")[-1] for call in bench.calls("analysis.storySummary")]
    assert asked == ["maxWords=800", "maxWords=640", "maxWords=512"]
    assert book.story_summary is not None and len(book.story_summary.split()) == 2000
    assert book.input_tokens == 100 * (7 + 3 + 1 + 2)  # Every try pays its tokens.


def test_while_the_story_is_written_the_book_says_which_try_it_is_at(bench: Bench) -> None:
    book = bench.waiting_book()
    seen: list[tuple[int, int]] = []

    def handler(call: ModelCall, number: int) -> str:
        if call.step == "analysis.storySummary":
            seen.append((book.story_try, book.story_tries))
            return words(2000 if number == 1 else 700)
        return default_reply(call, number)

    bench.model.handler = handler

    bench.run(book)

    assert seen == [(1, 3), (2, 3)]
    assert (book.story_try, book.story_tries) == (0, 0)


def test_once_the_story_and_the_summary_are_written_the_book_says_so_until_the_analysis_is_done(bench: Bench) -> None:
    bench.options = replace(bench.options, max_parallel_calls=4)
    book = bench.waiting_book()
    while_telling: list[bool] = []
    while_the_last_profile: list[bool] = []

    async def handler(call: ModelCall, number: int) -> str:
        if call.step in ("analysis.storySummary", "analysis.bookSummary"):
            while_telling.append(book.story_written)
        if call.step == "analysis.characterProfile" and "characterName=Toinette" in call.system:
            for _ in range(500):
                if book.story_written:
                    break
                await asyncio.sleep(0.01)
            while_the_last_profile.append(book.story_written)
        return default_reply(call, number)

    bench.model.handler = handler

    bench.run(book)

    assert book.status == BookStatus.DONE
    assert while_telling == [False, False]
    assert while_the_last_profile == [True]
    assert book.story_written is False  # Only said while the analysis runs.


# ---- The passages (docs/specs/rag.md, sections 5 and 6) ----


class PassageBench(Bench):
    """An analysis with a model chosen for vectorization."""

    def __init__(self) -> None:
        super().__init__()
        self.settings = ChosenModel(embedding=EMBEDDING)
        self.index = MemoryPassageIndex()
        self.embeddings = FakeEmbeddings()

    def analyzer(self) -> BookAnalyzer:
        indexer = BookIndexer(self.index, self.settings, self.embeddings)
        return BookAnalyzer(
            self.books,
            self.texts,
            self.settings,
            self.model,
            self.prompts,
            self.checkpointer,
            self.options,
            self.clock,
            passages=self.index,
            indexer=indexer,
        )


def key_of(book: Book) -> BookKey:
    return BookKey(BookShelf.LIBRARY, str(book.id))


def scenes_covering(user: str) -> str:
    """A part answered with one scene over all its passages, as a good model does."""
    numbers = [int(number) for number in re.findall(r"\[P(\d+)\]", user)]
    item = {"summary": "A scene happens.", "present": ["Argan"], "firstPassage": numbers[0], "lastPassage": numbers[-1]}
    return '{"characters":[' + note("Argan") + "," + note("Toinette") + '],"scenes":[' + json.dumps(item) + "]}"


def test_with_a_model_for_vectorization_the_parts_are_read_passage_by_passage_and_the_passages_are_kept_and_indexed() -> None:
    bench = PassageBench()
    bench.model.handler = lambda call, number: scenes_covering(call.user) if call.is_part else default_reply(call, number)
    book = bench.waiting_book()

    assert bench.run(book) is None

    parts = [call for call in bench.model.calls if call.is_part]
    assert [call.user for call in parts] == ["[P1] Page one text.", "[P2] Page two text.", "[P3] Page three text."]
    assert all("passageRanges=[analysis.passageRanges]" in call.system for call in parts)
    kept = bench.index.get_passages(key_of(book))
    assert [(passage.number, passage.text) for passage in kept] == [
        (1, "Page one text."),
        (2, "Page one text. Page two text."),  # Each passage starts again with the last sentence of the one before.
        (3, "Page two text. Page three text."),
    ]
    assert all(passage.scenes == (PassageScene("A scene happens.", ("Argan",)),) for passage in kept)
    state = bench.index.get_state(key_of(book))
    assert state is not None and state.embedding_model == "bge-m3"
    stored = bench.books.books[book.id]
    assert stored.status == BookStatus.DONE and stored.embedding_tokens == 10
    assert (stored.index_done, stored.index_total, stored.index_error_code) == (0, 0, None)


def test_without_a_model_for_vectorization_no_passage_is_kept_and_those_left_are_removed() -> None:
    bench = PassageBench()
    bench.settings.embedding = None
    book = bench.waiting_book()
    bench.index.save_passages(key_of(book), [StoredPassage(1, "Left by an earlier analysis.", ())])

    assert bench.run(book) is None

    assert all(not call.user.startswith("[P") for call in bench.model.calls)
    assert all("[analysis.passageRanges]" not in call.system for call in bench.model.calls)
    assert bench.index.get_state(key_of(book)) is None and bench.embeddings.calls == []


def test_an_indexing_that_fails_does_not_fail_the_analysis() -> None:
    bench = PassageBench()
    bench.embeddings.failure = ChatProviderError(ChatFailureKind.HTTP, "no", 401)
    book = bench.waiting_book()

    assert bench.run(book) is None

    stored = bench.books.books[book.id]
    assert stored.status == BookStatus.DONE and stored.index_error_code == str(IndexFailure.KEY_REFUSED)
    assert bench.index.get_state(key_of(book)) is not None  # The passages stay, to be indexed again.


def test_an_index_that_cannot_be_used_is_written_on_the_book() -> None:
    bench = PassageBench()
    book = bench.waiting_book()
    bench.index.problem = PassageIndexProblem.FILE_UNUSABLE

    assert bench.run(book) is None
    assert bench.books.books[book.id].index_error_code is None  # Off: the parts were read without passages.
    assert bench.embeddings.calls == []


# ---- Writing the book ----


class SlowBooks(MemoryBooks):
    """A disk that takes its time: each write holds the thread that makes it."""

    def save(self, book: Book) -> None:
        time.sleep(0.05)
        super().save(book)


def test_writing_the_book_never_holds_the_loop_that_serves_the_pages(bench: Bench) -> None:
    bench.books = SlowBooks()
    book = bench.waiting_book()
    gaps: list[float] = []

    async def scenario() -> None:
        analysis = asyncio.create_task(bench.analyzer().analyze(book.id))
        last = time.monotonic()
        while not analysis.done():
            await asyncio.sleep(0.005)
            now = time.monotonic()
            gaps.append(now - last)
            last = now
        await analysis

    asyncio.run(scenario())

    stored = bench.books.books[book.id]
    assert stored.status == BookStatus.DONE and stored.characters
    assert max(gaps) < 0.04


def test_a_stopped_analysis_writes_nothing_after_it_has_stopped(bench: Bench) -> None:
    bench.books = SlowBooks()
    book = bench.waiting_book()
    bench.model.delay = 0.2

    async def scenario() -> int:
        analysis = asyncio.create_task(bench.analyzer().analyze(book.id))
        await asyncio.sleep(0.1)
        analysis.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await analysis
        saves = bench.books.saves
        await asyncio.sleep(0.2)
        return bench.books.saves - saves

    assert asyncio.run(scenario()) == 0

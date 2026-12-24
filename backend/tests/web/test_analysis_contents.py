"""PAPER-104: where each step of an analysis is, read from what the book already counts (the .NET AnalysisContentsTests)."""

from collections.abc import Callable

from livingpaper.domain.book import Book, BookStatus
from livingpaper.web.analysis_contents import AnalysisStep, analysis_contents
from livingpaper.web.book_presenter import NUMERALS
from tests.samples import new_book


def running(shape: Callable[[Book], None] | None = None) -> Book:
    book = new_book()
    book.status = BookStatus.RUNNING
    if shape:
        shape(book)
    return book


def read(book: Book, stopped: bool = False, with_passages: bool = False) -> list[str]:
    """A word per chapter: waiting, now, done or stopped, with its count when it has one."""
    return [
        chapter.state.value + (f" {chapter.done}/{chapter.total}" if chapter.total > 0 else "")
        for chapter in analysis_contents(book, stopped, with_passages)
    ]


def parts(done: int, total: int) -> Callable[[Book], None]:
    def shape(book: Book) -> None:
        book.parts_done, book.parts_total = done, total

    return shape


def profiles(done: int, total: int, story_written: bool = False, index: tuple[int, int] = (0, 0)) -> Callable[[Book], None]:
    def shape(book: Book) -> None:
        book.parts_done = book.parts_total = 12
        book.profiles_done, book.profiles_total = done, total
        book.story_written = story_written
        book.index_done, book.index_total = index

    return shape


def test_the_chapters_are_five_and_a_sixth_when_the_passages_are_kept() -> None:
    steps = [AnalysisStep.READING, AnalysisStep.MEETING, AnalysisStep.PROFILES, AnalysisStep.STORY, AnalysisStep.PICTURES]

    assert [c.step for c in analysis_contents(running(), False, False)] == steps
    assert [c.step for c in analysis_contents(running(), False, True)] == [*steps, AnalysisStep.PASSAGES]


def test_a_book_that_waits_its_turn_has_nothing_at_work() -> None:
    def shape(book: Book) -> None:
        book.status = BookStatus.WAITING
        parts(4, 12)(book)

    assert read(running(shape)) == ["waiting"] * 5


def test_the_reading_goes_first_then_the_meeting() -> None:
    assert read(running()) == ["now", *["waiting"] * 4]
    assert read(running(parts(5, 12))) == ["now 5/12", *["waiting"] * 4]
    assert read(running(parts(12, 12))) == ["done 12/12", "now", *["waiting"] * 3]


def test_the_profiles_and_the_story_are_at_work_together() -> None:
    assert read(running(profiles(4, 10))) == ["done 12/12", "done", "now 4/10", "now", "waiting"]
    assert read(running(profiles(4, 10, story_written=True))) == ["done 12/12", "done", "now 4/10", "done", "waiting"]


def test_the_pictures_come_after_the_profiles_and_the_story() -> None:
    assert read(running(profiles(2, 2, True)))[-1] == "now"
    assert read(running(profiles(2, 2, True)), with_passages=True)[-2:] == ["now", "waiting"]
    assert read(running(profiles(2, 2, True, (0, 340))), with_passages=True)[-2:] == ["done", "now 0/340"]


def test_the_passages_count_themselves_once_they_are_at_work() -> None:
    assert read(running(profiles(2, 2, True)), with_passages=True)[-1] == "waiting"
    assert read(running(profiles(2, 2, True, (120, 340))), with_passages=True)[-1] == "now 120/340"


def test_an_analysis_that_stopped_says_where_and_keeps_what_was_done() -> None:
    def failed(book: Book) -> None:
        profiles(4, 10)(book)
        book.status = BookStatus.FAILED

    assert read(running(failed), stopped=True) == ["done 12/12", "done", "stopped 4/10", "stopped", "waiting"]
    assert read(running(lambda book: setattr(book, "status", BookStatus.FAILED)), stopped=True) == [
        "stopped",
        *["waiting"] * 4,
    ]


def test_a_book_interrupted_while_it_waited_has_nothing_stopped() -> None:
    assert read(running(lambda book: setattr(book, "status", BookStatus.WAITING)), stopped=True) == ["waiting"] * 5


def test_every_chapter_has_its_numeral() -> None:
    assert len(NUMERALS) >= len(AnalysisStep)

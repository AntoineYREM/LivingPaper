"""The steps of an analysis as the chapters of a table of contents (PAPER-104), read from what the book already counts: the parts
are read, the characters are chosen, then their profiles and the story are written together, the pictures are chosen, and last the
passages are prepared when a model for vectorization is chosen."""

from dataclasses import dataclass
from enum import StrEnum

from livingpaper.domain.book import Book, BookStatus


class AnalysisStep(StrEnum):
    READING = "reading"
    MEETING = "meeting"
    PROFILES = "profiles"
    STORY = "story"
    PICTURES = "pictures"
    PASSAGES = "passages"


class ChapterState(StrEnum):
    # The value is the end of the class of the chapter in the style sheet (toc__item--now).
    WAITING = "waiting"
    NOW = "now"
    DONE = "done"
    STOPPED = "stopped"


@dataclass(frozen=True)
class AnalysisChapter:
    step: AnalysisStep
    state: ChapterState
    # total is 0 for a step that counts nothing.
    done: int = 0
    total: int = 0


def analysis_contents(book: Book, stopped: bool, with_passages: bool) -> list[AnalysisChapter]:
    """stopped: the analysis failed or was interrupted; what was at work is where it stopped."""
    # A book that waits its turn may still hold the counts of an earlier try: nothing of this one has started.
    started = book.status != BookStatus.WAITING
    read = started and book.parts_total > 0 and (book.parts_done >= book.parts_total or book.profiles_total > 0)
    met = started and book.profiles_total > 0

    def at_work(done: bool, begun: bool) -> ChapterState:
        if not started or not begun:
            return ChapterState.WAITING
        if done:
            return ChapterState.DONE
        return ChapterState.STOPPED if stopped else ChapterState.NOW

    def counted(step: AnalysisStep, state: ChapterState, done: int, total: int) -> AnalysisChapter:
        return (
            AnalysisChapter(step, state)
            if state == ChapterState.WAITING
            else AnalysisChapter(step, state, min(done, total), total)
        )

    told = met and book.story_written and book.profiles_done >= book.profiles_total
    # Nothing counts the choice of the pictures: it is over when the passages, or the end of the analysis, come after it.
    indexing = started and with_passages and book.index_total > 0

    chapters = [
        counted(AnalysisStep.READING, at_work(read, begun=True), book.parts_total if read else book.parts_done, book.parts_total),
        AnalysisChapter(AnalysisStep.MEETING, at_work(met, read)),
        counted(
            AnalysisStep.PROFILES,
            at_work(book.profiles_done >= book.profiles_total, met),
            book.profiles_done,
            book.profiles_total,
        ),
        AnalysisChapter(AnalysisStep.STORY, at_work(book.story_written, met)),
        AnalysisChapter(AnalysisStep.PICTURES, at_work(indexing, told)),
    ]
    if with_passages:
        chapters.append(
            counted(
                AnalysisStep.PASSAGES, at_work(book.index_done >= book.index_total, indexing), book.index_done, book.index_total
            )
        )
    return chapters

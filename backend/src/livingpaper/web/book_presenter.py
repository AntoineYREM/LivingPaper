"""Puts a book into words for the pages that show it (the library and the page of a book): its status, its progress, what went wrong
and what the analysis cost. The templates only write these words down. Every text comes from the translation files.

Each key is written where it is used (a literal), so the test that looks for the keys in use can find it."""

from dataclasses import dataclass
from datetime import timedelta

from livingpaper.application.library import Library
from livingpaper.application.passages import IndexFailure, PassagesState, PassagesView
from livingpaper.domain.book import Book, BookStatus
from livingpaper.web.analysis_contents import AnalysisChapter, AnalysisStep, ChapterState, analysis_contents
from livingpaper.web.localization.localizer import Localizer

NUMERALS = ("I", "II", "III", "IV", "V", "VI")


@dataclass(frozen=True)
class BookRow:
    """A book as a page shows it. active: the analysis is waiting or running here, so the page refreshes by itself. progress_value
    and progress_max: for the progress bar, None when nothing is counted yet."""

    book: Book
    status: str
    status_class: str
    progress: str | None = None
    progress_value: int | None = None
    progress_max: int | None = None
    problem: str | None = None
    warning: str | None = None
    can_retry: bool = False
    active: bool = False
    meta: str = ""


@dataclass(frozen=True)
class ChapterLine:
    """A chapter as the page shows it. share: how far its dots are inked, from 0 to 1, written as the style sheet reads it."""

    numeral: str
    title: str
    state: str
    kind: str
    share: str
    note: str | None


@dataclass(frozen=True)
class ProgressPanel:
    """The progress on the page of a book: what is said of the book, then its steps."""

    row: BookRow
    chapters: list[ChapterLine]


@dataclass(frozen=True)
class PassagesPanel:
    """The passages of a book as its page shows them. progress: not None while they are indexed, and the page then refreshes by
    itself. action: the words of the button that asks for the indexing, None when there is nothing to ask."""

    book: Book
    text: str
    problem: str | None = None
    action: str | None = None
    progress: str | None = None
    done: int | None = None
    total: int | None = None

    @property
    def active(self) -> bool:
        return self.progress is not None


class BookPresenter:
    def __init__(self, library: Library, t: Localizer) -> None:
        self.library = library
        self.t = t

    def describe(self, book: Book) -> BookRow:
        t = self.t
        if book.status == BookStatus.DONE:
            return BookRow(book, t("books.status.done"), "status--ready", warning=self._skipped(book), meta=self._done_meta(book))
        if book.status == BookStatus.FAILED:
            return BookRow(
                book,
                t("books.status.failed"),
                "status--failed",
                problem=self._problem(book.error_code, book.error_detail),
                can_retry=book.error_code != "TextMissing",
            )
        if self.library.is_interrupted(book):
            return BookRow(
                book, t("books.status.interrupted"), "status--failed", problem=self._problem("Interrupted", None), can_retry=True
            )
        if book.status == BookStatus.RUNNING:
            return self._running(book)
        return BookRow(book, t("books.status.waiting"), "", active=True)

    def progress(self, book: Book, with_passages: bool) -> ProgressPanel:
        row = self.describe(book)
        stopped = book.status == BookStatus.FAILED or self.library.is_interrupted(book)
        chapters = analysis_contents(book, stopped, with_passages or book.index_total > 0)
        lines = [
            ChapterLine(
                NUMERALS[index],
                self._chapter_title(chapter.step),
                self._chapter_state(chapter),
                chapter.state.value,
                _share(chapter),
                self._chapter_note(chapter.step, book) if chapter.state == ChapterState.NOW else None,
            )
            for index, chapter in enumerate(chapters)
        ]
        return ProgressPanel(row, lines)

    def passages(self, book: Book, view: PassagesView) -> PassagesPanel:
        t = self.t
        problem = None if view.failure is None else self._index_problem(view.failure)
        index_or_retry = t("book.passages.index") if problem is None else t("book.passages.retry")
        match view.state:
            case PassagesState.MISSING:
                return PassagesPanel(book, t("book.passages.missing"), problem)
            case PassagesState.NOT_INDEXED:
                return PassagesPanel(book, t("book.passages.pending"), problem, index_or_retry)
            case PassagesState.OUTDATED:
                return PassagesPanel(
                    book, t("book.passages.outdated", model=view.model or ""), problem, t("book.passages.reindex")
                )
            case PassagesState.INDEXING:
                total = view.total if view.total > 0 else view.passages
                progress = t("books.progress.indexing", done=view.done, total=total)
                return PassagesPanel(book, progress, progress=progress, done=view.done, total=total)
            case PassagesState.CHECKING:
                checking = t("book.passages.checking")
                return PassagesPanel(book, checking, progress=checking)
            case PassagesState.UNCHECKED if view.failure == IndexFailure.VECTORS_DIFFER:
                # A check that found other vectors says all there is to say: no second sentence.
                return PassagesPanel(book, t("book.passages.differ"), action=t("book.passages.reindex"))
            case PassagesState.UNCHECKED:
                return PassagesPanel(book, t("book.passages.unchecked"), problem, index_or_retry)
            case _:
                key = "book.passages.indexedOne" if view.passages == 1 else "book.passages.indexedOther"
                return PassagesPanel(book, t(key, count=view.passages, model=view.model or ""))

    def _index_problem(self, failure: IndexFailure) -> str:
        t = self.t
        match failure:
            case IndexFailure.NO_MODEL:
                return t("index.failure.noModel")
            case IndexFailure.MODEL_UNREACHABLE:
                return t("index.failure.modelUnreachable")
            case IndexFailure.KEY_REFUSED:
                return t("index.failure.keyRefused")
            case IndexFailure.CANNOT_VECTORIZE:
                return t("index.failure.cannotVectorize")
            case IndexFailure.PROVIDER_ERROR:
                return t("index.failure.providerError")
            case IndexFailure.INVALID_REPLY:
                return t("index.failure.invalidReply")
            case IndexFailure.INDEX_UNUSABLE:
                return t("index.failure.indexUnusable")
            case IndexFailure.VECTORS_DIFFER:
                return t("index.failure.vectorsDiffer")
            case _:
                return t("index.failure.unexpected")

    def facts(self, book: Book) -> list[tuple[str, str]]:
        """What the analysis cost, for the page of a finished book."""
        t = self.t
        number = t.format_number
        facts: list[tuple[str, str]] = []
        if book.model is not None:
            facts.append((t("books.model"), t("books.modelValue", model=book.model, provider=book.provider_name or "")))
        if book.started_at and book.finished_at and book.finished_at >= book.started_at:
            facts.append((t("books.duration"), self._duration(book.finished_at - book.started_at)))
        if book.input_tokens + book.output_tokens > 0:
            value = t(
                "books.tokensValue",
                input=number(book.input_tokens),
                cached=number(book.cached_input_tokens),
                output=number(book.output_tokens),
            )
            facts.append((t("books.tokens"), value))
        if book.embedding_tokens > 0:
            facts.append((t("books.embeddingTokens"), number(book.embedding_tokens)))
        return facts

    def _running(self, book: Book) -> BookRow:
        t = self.t
        status = t("books.status.running")
        # The last step of an analysis: the passages are turned into vectors.
        if book.index_total > 0:
            indexing = t("books.progress.indexing", done=book.index_done, total=book.index_total)
            return BookRow(book, status, "", indexing, book.index_done, book.index_total, active=True)
        if book.profiles_total > 0:
            profiles = t("books.progress.profiles", done=book.profiles_done, total=book.profiles_total)
            # The profiles go fast and the story and the summary go on after them: say what is being waited for.
            after: str | None = None
            if book.story_try > 1:
                after = t("books.progress.storyAgain", current=book.story_try, tries=book.story_tries)
            elif book.story_try == 1:
                after = t("books.progress.story", current=book.story_try, tries=book.story_tries)
            elif book.profiles_done >= book.profiles_total:
                after = t("books.progress.summary")
            text = profiles if after is None else f"{profiles}. {after}"
            return BookRow(book, status, "", text, book.profiles_done, book.profiles_total, active=True)
        if book.parts_total > 0:
            text = t("books.progress.parts", done=book.parts_done, total=book.parts_total)
            return BookRow(book, status, "", text, book.parts_done, book.parts_total, active=True)
        return BookRow(book, status, "", t("books.progress.starting"), active=True)

    def _chapter_title(self, step: AnalysisStep) -> str:
        t = self.t
        titles = {
            AnalysisStep.READING: t("books.chapter.reading"),
            AnalysisStep.MEETING: t("books.chapter.meeting"),
            AnalysisStep.PROFILES: t("books.chapter.profiles"),
            AnalysisStep.STORY: t("books.chapter.story"),
            AnalysisStep.PICTURES: t("books.chapter.pictures"),
        }
        return titles.get(step) or t("books.chapter.passages")

    def _chapter_note(self, step: AnalysisStep, book: Book) -> str:
        """What a step at work does, in a sentence. A story written again says why."""
        t = self.t
        if step == AnalysisStep.READING:
            return t("books.chapter.reading.note")
        if step == AnalysisStep.MEETING:
            return t("books.chapter.meeting.note")
        if step == AnalysisStep.PROFILES:
            return t("books.chapter.profiles.note")
        if step == AnalysisStep.STORY:
            if book.story_try > 1:
                return t("books.progress.storyAgain", current=book.story_try, tries=book.story_tries)
            return t("books.chapter.story.note")
        if step == AnalysisStep.PICTURES:
            return t("books.chapter.pictures.note")
        return t("books.chapter.passages.note")

    def _chapter_state(self, chapter: AnalysisChapter) -> str:
        t = self.t
        if chapter.state == ChapterState.DONE:
            return t("books.chapter.done")
        if chapter.state == ChapterState.WAITING:
            return t("books.chapter.waiting")
        if chapter.state == ChapterState.STOPPED:
            if chapter.total > 0:
                return t("books.chapter.stoppedAt", done=chapter.done, total=chapter.total)
            return t("books.chapter.stopped")
        if chapter.total > 0:
            return t("books.chapter.count", done=chapter.done, total=chapter.total)
        return t("books.chapter.now")

    def _done_meta(self, book: Book) -> str:
        parts = [self.t.plural("books.characterCount", len(book.characters))]
        if book.model is not None:
            parts.append(self.t("books.analyzedWith", model=book.model))
        return " · ".join(parts)

    def _skipped(self, book: Book) -> str | None:
        return self.t.plural("books.skipped", book.parts_skipped) if book.parts_skipped > 0 else None

    def _duration(self, span: timedelta) -> str:
        seconds = span.total_seconds()
        if seconds >= 60:
            return self.t("books.duration.minutes", minutes=int(seconds // 60), seconds=int(seconds) % 60)
        return self.t("books.duration.seconds", seconds=max(1, round(seconds)))

    def _problem(self, code: str | None, detail: str | None) -> str:
        t = self.t
        messages = {
            "NoModel": t("books.failure.noModel"),
            "ModelUnreachable": t("books.failure.modelUnreachable"),
            "ModelRefused": t("books.failure.modelRefused"),
            "InvalidReply": t("books.failure.invalidReply"),
            "ReplyTooLong": t("books.failure.replyTooLong"),
            "ContentFiltered": t("books.failure.contentFiltered"),
            "NoCharacters": t("books.failure.noCharacters"),
            "TextMissing": t("books.failure.textMissing"),
            "PromptFile": t("books.failure.promptFile"),
            "Interrupted": t("books.failure.interrupted"),
        }
        message = messages.get(code or "") or t("books.failure.unexpected")
        # The message already says everything for an interruption; its detail is a technical note in English for the file.
        if not detail or not detail.strip() or code == "Interrupted":
            return message
        return t("books.failure.withDetail", message=message, detail=detail)


def _share(chapter: AnalysisChapter) -> str:
    share = 1.0 if chapter.state == ChapterState.DONE else (chapter.done / chapter.total if chapter.total > 0 else 0.0)
    return f"{share:.3f}".rstrip("0").rstrip(".")

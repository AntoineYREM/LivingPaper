"""The use case "analyze a book" (BookAnalyzer and AnalysisRun in .NET), as a LangGraph graph:

    read_part (one per part, a few at a time) -> merge -> profile (one per character), summary, story -> plot -> scenery -> passages

1. each part of the book is read; the model notes its characters and its scenes;
2. the notes are merged: one character under several names becomes one, the most important are kept;
3. a profile for each kept character, the summary of the book and the story of the book scene by scene, then the short summary of
   the plot, written from the story;
4. the scenery of the book: the landscape and the looks its pages are drawn with, and the first words of its characters. When it
   fails, the pages are drawn with a simple one and the analysis goes on;
5. when a model for vectorization is chosen, the passages of the book are kept with the scenes that cover them, then turned into
   vectors (docs/specs/rag.md, sections 5 and 6). An indexing that fails does not fail the analysis: the book says why.

The graph keeps its state in a checkpointer (SQLite in the application) after each step. When a step fails, the steps that
succeeded beside it are kept too: a retry resumes the graph where it stopped and pays for nothing twice. The state holds the notes
of the analysis, never the text of the book, and is deleted when the analysis is done.

Everything the model writes is cut to its limit; nothing the model writes is trusted to have the right shape. The book is kept up to
date as the graph goes (progress, tokens), so its page can show where the analysis is."""

import asyncio
import contextlib
import copy
import json
import logging
import operator
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Annotated, Any, Protocol, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from livingpaper.application import analysis_notes as notes_of
from livingpaper.application.analysis_notes import ChosenCharacter, PartNotes, PartRead
from livingpaper.application.analysis_options import AnalysisError, AnalysisFailure, AnalysisOptions
from livingpaper.application.book_indexer import BookIndexer
from livingpaper.application.book_splitter import split_book, strip_boilerplate
from livingpaper.application.book_text import BookTextStore
from livingpaper.application.books import BookRepository
from livingpaper.application.chat_models import (
    ChatFailureKind,
    ChatMessage,
    ChatModel,
    ChatModelFactory,
    ChatProviderError,
    UsageMeter,
)
from livingpaper.application.passage_cutter import cut_passages
from livingpaper.application.passages import (
    BookKey,
    BookShelf,
    IndexFailure,
    Passage,
    PassageIndex,
    PassageIndexUnusableError,
    PassageScene,
    StoredPassage,
)
from livingpaper.application.prompts import PromptFileError, PromptKeys, PromptProvider, PromptVariables
from livingpaper.application.scenery_chooser import choose_scenery
from livingpaper.application.settings import SettingsFileError
from livingpaper.application.story_budget import TIGHTENING, TOLERANCE, count_words, story_words
from livingpaper.application.story_fitter import fit_story
from livingpaper.application.tracing import NoTracing, Tracing, merged
from livingpaper.domain.book import Book, BookId, BookStatus, Character
from livingpaper.domain.limits import BookLimits, CharacterLimits, clip
from livingpaper.domain.providers import LlmProvider
from livingpaper.domain.scenery import read_scenery, scenery_document

logger = logging.getLogger(__name__)

_V = PromptVariables


class AnalysisModelSource(Protocol):
    def analysis_provider(self) -> LlmProvider | None:
        """The model chosen to analyze books, with its key; None when none is chosen. Raises SettingsFileError."""
        ...


def _merged(old: dict[str, str], new: dict[str, str]) -> dict[str, str]:
    return {**old, **new}


class AnalysisState(TypedDict, total=False):
    """What the graph keeps between its steps. Texts only (the notes in JSON), so the checkpoint can be read by any version."""

    # The notes of each part, by its number from 1.
    parts: Annotated[dict[str, str], _merged]
    # The characters chosen by the merge.
    merge: str
    # The profile of each chosen character, by its position from 1.
    profiles: Annotated[dict[str, str], _merged]
    summary: str
    # Empty when the parts gave no scene: the book then has no story.
    story: str
    # Empty when the content filter refused it: the book does without.
    plot: str
    # The scenery in JSON; empty when none could be chosen: the pages are then drawn with a simple one.
    scenery: str
    # How many of the summary and the story are written (the page of the book says when both are).
    told: Annotated[int, operator.add]
    # How the book was cut into parts (see _cut_of): a resume with another cut would mix the parts of both.
    cut: str


class _Task(TypedDict, total=False):
    """The input a Send gives one step: the part or the character it works on."""

    index: int
    none: bool


class BookAnalyzer:
    def __init__(
        self,
        books: BookRepository,
        texts: BookTextStore,
        settings: AnalysisModelSource,
        models: ChatModelFactory,
        prompts: PromptProvider,
        checkpointer: BaseCheckpointSaver[Any],
        options: AnalysisOptions | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        passages: PassageIndex | None = None,
        indexer: BookIndexer | None = None,
        tracing: Tracing | None = None,
    ) -> None:
        self.books = books
        self.tracing = tracing or NoTracing()
        self.texts = texts
        self.settings = settings
        self.models = models
        self.prompts = prompts
        self.checkpointer = checkpointer
        self.options = options or AnalysisOptions()
        self.clock = clock
        self.passages = passages
        self.indexer = indexer

    async def analyze(self, book_id: BookId) -> AnalysisFailure | None:
        """Analyzes the book if it is waiting, or resumes it after a failure that was set back to waiting. Returns why the analysis
        stopped (the book is then "failed" and says why), or None when it is done or the book was left alone. Cancelled: the book
        stays "running" and is found interrupted later, which is how a retry gets it back."""
        book = self.books.get(book_id)
        if book is None or book.status != BookStatus.WAITING:
            return None
        return await _AnalysisRun(self, book).execute()

    async def forget(self, book_id: BookId) -> None:
        """Deletes what an analysis of the book kept between its steps."""
        await self.checkpointer.adelete_thread(str(book_id))


class _AnalysisRun:
    def __init__(self, analyzer: BookAnalyzer, book: Book) -> None:
        self.analyzer = analyzer
        self.options = analyzer.options
        self.book = book
        self.usage = UsageMeter()
        self.calls = asyncio.Semaphore(max(1, self.options.max_parallel_calls))
        self.model: ChatModel | None = None
        self.provider: LlmProvider | None = None
        self.parts: list[str] = []
        # The passages of the book when they are kept (a model for vectorization is chosen), else None; and those of each part.
        self.passages: list[Passage] | None = None
        self.passages_of_part: dict[int, list[Passage]] = {}
        self.text_length = 0
        # What the steps after the merge read: a step started by a Send gets its own input, not the state.
        self.part_notes: list[PartNotes] = []
        self.chosen: list[ChosenCharacter] = []
        self.all_notes = ""
        # How many of the summary and the story are written.
        self.told = 0
        # The failure of a call that stops the analysis.
        self.stopped: AnalysisError | None = None
        self.config: RunnableConfig = {"configurable": {"thread_id": str(book.id)}}
        # The book is written by a task of its own, in a thread, so the loop that streams the chat never waits for the disk.
        self._writer: asyncio.Task[None] | None = None
        self._dirty = False
        self._write_error: Exception | None = None

    async def execute(self) -> AnalysisFailure | None:
        try:
            return await self._execute()
        finally:
            # Stopped or not, nothing is written after the run: a book deleted meanwhile must not come back.
            await self._stop_writing()

    async def _execute(self) -> AnalysisFailure | None:
        self._update(_start_running(self.analyzer.clock()))
        heartbeat = asyncio.create_task(self._beat())
        try:
            await self._pipeline()
            return None
        except AnalysisError as error:
            failure = error
        except Exception as error:
            # Only the kind of error: its message could hold a passage of the book.
            failure = AnalysisError(AnalysisFailure.UNEXPECTED, type(error).__name__)
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat
        self._update(_stop_failed(failure, self.usage))
        await self._flush()
        return failure.failure

    async def _pipeline(self) -> None:
        self._prepare_model()
        text = self.analyzer.texts.read(self.book.id)
        # The pages that Project Gutenberg wraps around a book (license, donations) are not the story: they are not read.
        text = None if text is None else strip_boilerplate(text)
        self.parts = [] if text is None else split_book(text, self.options.pages_per_part, self.options.characters_per_page)
        if not self.parts:
            raise AnalysisError(AnalysisFailure.TEXT_MISSING)
        self.text_length = len(text or "")
        indexer = self.analyzer.indexer
        if text is not None and self.analyzer.passages is not None and indexer is not None and indexer.is_on():
            # A PDF has lost its paragraphs: its line breaks are only the ends of its pages.
            self.passages = cut_passages(self.parts, lines_are_paragraphs="\f" not in text)
            for passage in self.passages:
                self.passages_of_part.setdefault(passage.part, []).append(passage)

        graph = self._graph()
        snapshot = await graph.aget_state(self.config)
        cut = _cut_of(self.parts)
        # A state kept before the cut was remembered has none: it is resumed, as it was then.
        resume = bool(snapshot.next) and snapshot.values.get("cut", cut) == cut
        if not resume:
            # What a finished or abandoned graph left: this analysis starts over.
            await self.analyzer.checkpointer.adelete_thread(str(self.book.id))
        values: Mapping[str, Any] = snapshot.values if resume else {}
        if "merge" in values:
            self._remember(values)
        self.told = values.get("told", 0)
        self._update(lambda book: _show_start(book, len(self.parts), values))
        traced = merged(self.config, self.analyzer.tracing.config("book-analysis", metadata={"book.id": str(self.book.id)}))
        state = await graph.ainvoke(None if resume else {"cut": cut}, traced, durability="sync")
        self._finish(state)
        await self._flush()
        # The book is saved as done first. What is left over (the steps, the text) is cleaned up after: if that fails the book is
        # still done, and deleting the book deletes the rest.
        try:
            await self.analyzer.forget(self.book.id)
            self.analyzer.texts.delete(self.book.id)
        except OSError:
            logger.warning("What the analysis of book %s left could not be cleaned up.", self.book.id)

    def _prepare_model(self) -> None:
        try:
            provider = self.analyzer.settings.analysis_provider()
        except SettingsFileError:
            raise AnalysisError(AnalysisFailure.NO_MODEL, "settings.json") from None
        if provider is None:
            raise AnalysisError(AnalysisFailure.NO_MODEL)
        self.provider = provider
        try:
            self.model = self.analyzer.models.create(provider)
        except ValueError:
            raise AnalysisError(AnalysisFailure.MODEL_UNREACHABLE, "invalid address") from None

    # ---- The graph ----

    def _graph(self) -> Any:
        builder = StateGraph(AnalysisState)
        builder.add_node("read_part", self._read_part, input_schema=_Task)
        builder.add_node("merge", self._merge)
        builder.add_node("profile", self._profile, input_schema=_Task)
        builder.add_node("summary", self._summary, input_schema=_Task)
        builder.add_node("story", self._story, input_schema=_Task)
        builder.add_node("plot", self._plot)
        builder.add_node("scenery", self._scenery)
        builder.add_node("passages", self._keep_passages)
        builder.add_conditional_edges(START, self._to_parts, ["read_part"])
        builder.add_edge("read_part", "merge")
        builder.add_conditional_edges("merge", self._to_telling, ["profile", "summary", "story"])
        for step in ("profile", "summary", "story"):
            builder.add_edge(step, "plot")
        builder.add_edge("plot", "scenery")
        builder.add_edge("scenery", "passages")
        builder.add_edge("passages", END)
        return builder.compile(checkpointer=self.analyzer.checkpointer)

    def _to_parts(self, state: AnalysisState) -> list[Send]:
        return [Send("read_part", {"index": index}) for index in range(len(self.parts))]

    def _to_telling(self, state: AnalysisState) -> list[Send]:
        self._remember(state)
        work = [Send("profile", {"index": index}) for index in range(len(self.chosen))]
        work.append(Send("summary", {}))
        # The story is told from the scenes the parts gave. With none, there is nothing to tell: the book has no story, which the
        # chat copes with.
        work.append(Send("story", {"none": not notes_of.has_scenes(self.part_notes)}))
        return work

    def _remember(self, state: Mapping[str, Any]) -> None:
        self.part_notes = _part_notes(state)
        self.chosen = notes_of.chosen_from_json(state["merge"])
        self.all_notes = notes_of.combine(self.part_notes, self.options.max_characters_per_part, self.options.max_notes_letters)

    # ---- The parts ----

    async def _read_part(self, state: _Task) -> dict[str, Any]:
        index = state["index"]
        read: PartRead | None = None
        passages = self.passages_of_part.get(index, [])
        for key in (PromptKeys.READ_PART, PromptKeys.READ_PART_SIMPLE):
            # With kept passages, the rich notes read the part passage by passage, each with its number (without what it repeats
            # of the one before), and say which passages each scene covers. The simple notes read the text alone.
            numbered = key == PromptKeys.READ_PART and bool(passages)
            user = "\n".join(f"[P{passage.number}] {passage.body}" for passage in passages) if numbered else self.parts[index]
            span = (passages[0].number, passages[-1].number) if numbered else None
            try:
                variables = {_V.BOOK_TITLE: self.book.title}
                if key == PromptKeys.READ_PART:
                    variables[_V.PASSAGE_RANGES] = self._render(PromptKeys.PASSAGE_RANGES, {}) if numbered else ""
                system = self._render(key, variables)
                read = await self._ask(system, user, _part_reader(span))
                # The simple notes hold no scenes, whatever the model adds: the story has a hole where this part is.
                if key == PromptKeys.READ_PART_SIMPLE:
                    read = PartRead(read.characters, None)
                break
            except ChatProviderError as error:
                if error.kind != ChatFailureKind.CONTENT_FILTERED:
                    raise
                # Rich notes ask about personalities, which a filter may refuse for a dark scene: the simple notes are tried,
                # then the part is left out. The filter is random: the same part may pass another time.
        notes = PartNotes(index + 1, read is None, [] if read is None else read.characters, None if read is None else read.scenes)
        self._update(lambda book: _count_part(book, notes.skipped))
        return {"parts": {str(index + 1): notes_of.part_notes_to_json(notes)}}

    # ---- The merge ----

    async def _merge(self, state: AnalysisState) -> dict[str, Any]:
        all_notes = notes_of.combine(_part_notes(state), self.options.max_characters_per_part, self.options.max_notes_letters)
        system = self._render(
            PromptKeys.MERGE_CHARACTERS, {_V.BOOK_TITLE: self.book.title, _V.MAX_CHARACTERS: str(self.options.max_characters)}
        )
        chosen = await self._ask_step(
            system, all_notes, lambda reply: notes_of.try_read_merge(reply, self.options.max_characters)
        )
        if not chosen:
            raise AnalysisError(AnalysisFailure.NO_CHARACTERS)
        self._update(lambda book: _show_profiles(book, len(chosen), 0))
        return {"merge": notes_of.chosen_to_json(chosen)}

    # ---- The profiles, the summary, the story and the plot ----

    async def _profile(self, state: _Task) -> dict[str, Any]:
        index = state["index"]
        character = self.chosen[index]
        system = self._render(
            PromptKeys.CHARACTER_PROFILE,
            {
                _V.BOOK_TITLE: self.book.title,
                _V.CHARACTER_NAME: character.name,
                _V.SHORT_DESCRIPTION: character.short_description,
            },
        )
        profile = clip(await self._ask_text(system, self.all_notes), CharacterLimits.CHAT_PROFILE)
        self._update(_count_profile)
        return {"profiles": {str(index + 1): profile}}

    async def _summary(self, state: _Task) -> dict[str, Any]:
        system = self._render(PromptKeys.BOOK_SUMMARY, {_V.BOOK_TITLE: self.book.title})
        summary = clip(await self._ask_text(system, self.all_notes), CharacterLimits.SUMMARY)
        self._count_told()
        return {"summary": summary, "told": 1}

    async def _story(self, state: _Task) -> dict[str, Any]:
        if state.get("none"):
            self._count_told()
            return {"story": "", "told": 1}
        budget = story_words(self.text_length, self.options)

        def before_try(attempt: int, tries: int) -> None:
            self._update(lambda book: _show_story_try(book, attempt, tries))

        scenes = notes_of.combine_scenes(self.part_notes, self.options.max_notes_letters)
        story = await self._write_within(PromptKeys.STORY_SUMMARY, scenes, budget, before_try)
        self._count_told()
        return {"story": fit_story(story, CharacterLimits.STORY_SUMMARY), "told": 1}

    async def _plot(self, state: AnalysisState) -> dict[str, Any]:
        """The plot in a few hundred words, from the story. Empty when there is no story, or when the content filter refuses it:
        the book does without."""
        story = state.get("story", "")
        if not story:
            return {"plot": ""}
        try:
            plot = await self._write_within(PromptKeys.PLOT_SUMMARY, story, self.options.plot_summary_words, None)
        except AnalysisError as error:
            if error.failure != AnalysisFailure.CONTENT_FILTERED:
                raise
            return {"plot": ""}
        return {"plot": fit_story(plot, CharacterLimits.PLOT_SUMMARY)}

    # ---- The scenery ----

    async def _scenery(self, state: AnalysisState) -> dict[str, Any]:
        """What the pages of the book are drawn with. Never a reason to stop: the notes and the story are paid for."""
        scenery = await choose_scenery(
            self._complete,
            self.analyzer.prompts,
            self.book.title,
            state["summary"],
            state.get("plot", ""),
            _characters(state),
        )
        # A call that failed here stops nothing else.
        self.stopped = None
        return {"scenery": "" if scenery is None else json.dumps(scenery_document(scenery), ensure_ascii=False)}

    # ---- The passages ----

    async def _keep_passages(self, state: AnalysisState) -> dict[str, Any]:
        """Keeps the passages of the book, each with the scenes that cover it, then turns them into vectors. With no passages to
        keep, those an earlier analysis left under the same address are removed: they would not be those of this one. An index
        that fails does not stop the analysis."""
        index = self.analyzer.passages
        if index is None:
            return {}
        key = BookKey(BookShelf.LIBRARY, str(self.book.id))
        parts = _part_notes(state)
        try:
            if index.check() is not None:
                return {}
            if self.passages is None:
                await asyncio.to_thread(index.delete, key)
                return {}
            kept = [_stored(passage, parts[passage.part]) for passage in self.passages]
            await asyncio.to_thread(index.save_passages, key, kept)
        except PassageIndexUnusableError:
            if self.passages is not None:
                self._update(lambda book: setattr(book, "index_error_code", str(IndexFailure.INDEX_UNUSABLE)))
            return {}
        if self.analyzer.indexer is not None:
            await self.analyzer.indexer.index_passages(key, self._update)
        return {}

    async def _write_within(self, key: str, source: str, budget: int, before_try: Callable[[int, int], None] | None) -> str:
        """A text of about "budget" words. A model often writes more than it is told: a text over the budget is asked again, with
        a tighter limit each time, and the shortest is kept."""
        shortest: str | None = None
        tries = max(0, self.options.story_tightening_retries) + 1
        for attempt in range(tries):
            if before_try is not None:
                before_try(attempt + 1, tries)
            asked = int(budget * TIGHTENING**attempt)
            system = self._render(key, {_V.BOOK_TITLE: self.book.title, _V.MAX_WORDS: str(asked)})
            text = await self._ask_text(system, source)
            if shortest is None or count_words(text) < count_words(shortest):
                shortest = text
            if count_words(text) <= budget * TOLERANCE:
                break
        return shortest or ""

    def _count_told(self) -> None:
        """The page of the book says the story is written when the summary and the story both are."""
        self.told += 1
        if self.told >= 2:
            self._update(_show_told)

    # ---- The end ----

    def _finish(self, state: Mapping[str, Any]) -> None:
        characters = _characters(state)
        scenery = read_scenery(json.loads(state.get("scenery") or "null"), [item.position for item in characters])
        parts = _part_notes(state)
        story = state.get("story") or None
        plot = state.get("plot") or None
        provider = self._ready(self.provider)

        def done(book: Book) -> None:
            book.characters = characters
            book.summary = state["summary"]
            book.translations = {}
            book.scenery = scenery
            book.story_summary = story
            book.story_summary_partial = notes_of.has_gaps(parts) or story is None
            book.plot_summary = plot
            book.provider_name = clip(provider.name, BookLimits.PROVIDER_NAME)
            book.model = clip(provider.model, BookLimits.MODEL_NAME)
            book.status = BookStatus.DONE
            book.error_code = None
            book.error_detail = None
            book.parts_done = book.parts_total
            book.profiles_done = book.profiles_total
            book.story_try = book.story_tries = 0
            book.story_written = False
            book.finished_at = self.analyzer.clock()
            _add_usage(book, self.usage)

        self._update(done)

    # ---- Asking the model ----

    async def _ask[T](self, system: str, user: str, read: Callable[[str], T | None]) -> T:
        """Asks until the reply can be read: the first try and invalid_reply_retries more. An unreadable reply is never replaced
        by a default value that would hide it."""
        attempt = 0
        while True:
            result = read(await self._complete(system, user))
            if result is not None:
                return result
            if attempt >= self.options.invalid_reply_retries:
                # No text of the reply: it comes from the book.
                raise AnalysisError(AnalysisFailure.INVALID_REPLY, f"the reply could not be read after {attempt + 1} tries")
            attempt += 1

    async def _ask_step[T](self, system: str, user: str, read: Callable[[str], T | None]) -> T:
        """The same for a step with no simpler version: a content filter then stops the analysis."""
        try:
            return await self._ask(system, user, read)
        except ChatProviderError as error:
            if error.kind == ChatFailureKind.CONTENT_FILTERED:
                raise AnalysisError(AnalysisFailure.CONTENT_FILTERED) from None
            raise

    async def _ask_text(self, system: str, user: str) -> str:
        return await self._ask_step(system, user, lambda reply: reply.strip() or None)

    async def _complete(self, system: str, user: str) -> str:
        """One call, at most max_parallel_calls at the same time. The client has already retried the passing failures; what comes
        out here is final. A content filter is raised as it is: the step decides."""
        model = self._ready(self.model)
        async with self.calls:
            # A call that failed for good stops the analysis: the calls waiting for their turn are not made.
            if self.stopped is not None:
                raise self.stopped
            try:
                return await model.complete([ChatMessage("system", system), ChatMessage("user", user)], self.usage)
            except ChatProviderError as error:
                if error.kind == ChatFailureKind.CONTENT_FILTERED:
                    raise
                self.stopped = _classify(error)
                raise self.stopped from None

    @staticmethod
    def _ready[T](value: T | None) -> T:
        """What _prepare_model set: missing only through a bug."""
        if value is None:
            raise AnalysisError(AnalysisFailure.UNEXPECTED, "no model")
        return value

    def _render(self, key: str, variables: Mapping[str, str]) -> str:
        try:
            return self.analyzer.prompts.render(key, variables)
        except PromptFileError as error:
            raise AnalysisError(AnalysisFailure.PROMPT_FILE, str(error)) from None

    # ---- The state and the book ----

    def _update(self, change: Callable[[Book], None]) -> None:
        """Changes the book and has it written. The steps run on one loop and this never waits: two changes never cross. The
        writes are made one at a time, each of the book as it is then; changes made during a write are written by the next one."""
        change(self.book)
        self.book.updated_at = self.analyzer.clock()
        self._dirty = True
        if self._writer is None or self._writer.done():
            self._writer = asyncio.get_running_loop().create_task(self._write())

    async def _write(self) -> None:
        while self._dirty:
            self._dirty = False
            snapshot = copy.deepcopy(self.book)
            try:
                await asyncio.to_thread(self.analyzer.books.save, snapshot)
            except Exception as error:
                self._write_error = error

    async def _flush(self) -> None:
        """Waits until the book is written as it is now; raises what made the last write fail."""
        while self._writer is not None and not self._writer.done():
            await asyncio.shield(self._writer)
        error, self._write_error = self._write_error, None
        if error is not None:
            raise error

    async def _stop_writing(self) -> None:
        """The write under way, if any, ends (a thread cannot be stopped); none follows it."""
        self._dirty = False
        writer = self._writer
        if writer is not None and not writer.done():
            with contextlib.suppress(Exception):
                await asyncio.shield(writer)

    async def _beat(self) -> None:
        """Writes the book now and then, so a long call is not taken for a stopped analysis. Progress is only for display: a
        failure to write it must not stop the analysis."""
        while True:
            await asyncio.sleep(self.options.heartbeat_every.total_seconds())
            self._update(lambda book: None)
            if self._write_error is not None:
                self._write_error = None
                logger.warning("The progress of book %s could not be written.", self.book.id)


def _classify(error: ChatProviderError) -> AnalysisError:
    """Never the message of the client: only the kind of failure or the HTTP status."""
    if error.kind == ChatFailureKind.HTTP and error.status_code in (400, 401, 403, 404):
        return AnalysisError(AnalysisFailure.MODEL_REFUSED, f"HTTP {error.status_code}")
    if error.kind == ChatFailureKind.HTTP:
        return AnalysisError(AnalysisFailure.MODEL_UNREACHABLE, f"HTTP {error.status_code}")
    if error.kind in (ChatFailureKind.INVALID_RESPONSE, ChatFailureKind.EMPTY_REPLY):
        return AnalysisError(AnalysisFailure.INVALID_REPLY, str(error.kind))
    if error.kind == ChatFailureKind.REPLY_TOO_LONG:
        return AnalysisError(AnalysisFailure.REPLY_TOO_LONG, str(error.kind))
    return AnalysisError(AnalysisFailure.MODEL_UNREACHABLE, str(error.kind))


def _cut_of(parts: list[str]) -> str:
    """The number of parts and the length of each: what the parts of a resumed analysis must match."""
    return ",".join(str(len(part)) for part in parts)


def _part_reader(span: tuple[int, int] | None) -> Callable[[str], PartRead | None]:
    """Reads the notes of a part; span: the numbers of its first and last passages when it was sent with them."""
    return lambda reply: notes_of.try_read_part(reply, span)


def _stored(passage: Passage, part: PartNotes) -> StoredPassage:
    scenes = tuple(
        PassageScene(scene.summary, tuple(scene.present))
        for scene in part.scenes or []
        if scene.first_passage is not None
        and scene.last_passage is not None
        and scene.first_passage <= passage.number <= scene.last_passage
    )
    return StoredPassage(passage.number, passage.text, scenes)


def _part_notes(state: Mapping[str, Any]) -> list[PartNotes]:
    parts: dict[str, str] = state.get("parts", {})
    return [notes_of.part_notes_from_json(parts[key]) for key in sorted(parts, key=int)]


def _characters(state: Mapping[str, Any]) -> list[Character]:
    profiles: Mapping[str, str] = state["profiles"]
    return [
        Character(index + 1, character.name, character.short_description, profiles[str(index + 1)])
        for index, character in enumerate(notes_of.chosen_from_json(state["merge"]))
    ]


def _add_usage(book: Book, usage: UsageMeter) -> None:
    book.input_tokens += usage.input_tokens
    book.cached_input_tokens += usage.cached_input_tokens
    book.output_tokens += usage.output_tokens


def _start_running(now: datetime) -> Callable[[Book], None]:
    def change(book: Book) -> None:
        book.status = BookStatus.RUNNING
        book.started_at = now
        book.finished_at = None
        book.error_code = None
        book.error_detail = None

    return change


def _stop_failed(error: AnalysisError, usage: UsageMeter) -> Callable[[Book], None]:
    def change(book: Book) -> None:
        book.status = BookStatus.FAILED
        book.error_code = str(error.failure)
        book.error_detail = None if error.detail is None else clip(error.detail, BookLimits.ERROR_DETAIL)
        _add_usage(book, usage)

    return change


def _show_start(book: Book, parts_total: int, values: Mapping[str, Any]) -> None:
    """Where a new or resumed analysis stands."""
    parts = _part_notes(values)
    chosen = notes_of.chosen_from_json(values["merge"]) if "merge" in values else []
    book.parts_total = parts_total
    book.parts_done = len(parts)
    book.parts_skipped = sum(1 for part in parts if part.skipped)
    book.profiles_total = len(chosen)
    book.profiles_done = len(values.get("profiles", {}))
    book.story_try = book.story_tries = 0
    book.story_written = values.get("told", 0) >= 2
    book.index_done = book.index_total = 0
    book.index_error_code = None


def _count_part(book: Book, skipped: bool) -> None:
    book.parts_done += 1
    if skipped:
        book.parts_skipped += 1


def _show_profiles(book: Book, total: int, done: int) -> None:
    book.profiles_total = total
    book.profiles_done = done


def _count_profile(book: Book) -> None:
    book.profiles_done += 1


def _show_story_try(book: Book, attempt: int, tries: int) -> None:
    book.story_try = attempt
    book.story_tries = tries


def _show_told(book: Book) -> None:
    book.story_written = True

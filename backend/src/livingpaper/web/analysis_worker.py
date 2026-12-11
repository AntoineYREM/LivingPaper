"""Analyzes the books in the background, one at a time, so the user can leave the page (BookAnalysisWorker in .NET). It is the queue
behind AnalysisQueue: the pages put a book in it and the analysis runs here, on the event loop of the application. The same queue
turns the passages of a book already analyzed into vectors, when the user asks.

The pages call it from other threads (adding or deleting a book runs outside the loop), so everything it shares is behind a lock and
it wakes the loop with call_soon_threadsafe. It logs ids and codes, never a title, a text of the book or a key."""

import asyncio
import contextlib
import logging
import threading
from collections import deque
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from livingpaper.application.analysis_options import AnalysisFailure
from livingpaper.application.passages import BookShelf
from livingpaper.domain.book import BookId

logger = logging.getLogger(__name__)

Analyze = Callable[[BookId], Coroutine[Any, Any, AnalysisFailure | None]]
Index = Callable[[BookId], Coroutine[Any, Any, None]]

# How long deleting a book waits for its analysis to stop: a step only stops between two writes, which is quick.
_STOP_TIMEOUT = 30.0


_ANALYSIS, _INDEXING, _CHECK = "analysis", "indexing", "check"

# A book of the library or an example: an example is indexed under its own address, never analyzed.
_Key = tuple[BookShelf, BookId]


class _Ticket:
    """A place in the queue, and what to do there. A book taken out and queued again gets a new ticket: the old place is then
    skipped, and the end of the old run does not take the new place away. Compared by identity."""

    def __init__(self, work: str = _ANALYSIS) -> None:
        self.work = work


@dataclass
class _Current:
    key: _Key
    task: "asyncio.Task[Any]"
    done: threading.Event = field(default_factory=threading.Event)


class AnalysisWorker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._queued: dict[_Key, _Ticket] = {}
        self._waiting: deque[tuple[_Key, _Ticket]] = deque()
        self._current: _Current | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake: asyncio.Event | None = None

    # ---- AnalysisQueue: called from any thread ----

    def is_queued(self, book_id: BookId, shelf: BookShelf = BookShelf.LIBRARY) -> bool:
        with self._lock:
            return (shelf, book_id) in self._queued

    def enqueue(self, book_id: BookId) -> bool:
        return self._add((BookShelf.LIBRARY, book_id), _Ticket())

    def enqueue_indexing(self, book_id: BookId, shelf: BookShelf = BookShelf.LIBRARY) -> bool:
        return self._add((shelf, book_id), _Ticket(_INDEXING))

    def enqueue_check(self, book_id: BookId) -> bool:
        return self._add((BookShelf.LIBRARY, book_id), _Ticket(_CHECK))

    def _add(self, key: _Key, ticket: _Ticket) -> bool:
        with self._lock:
            if key in self._queued:
                return False
            self._queued[key] = ticket
            self._waiting.append((key, ticket))
        self._signal()
        return True

    def cancel(self, book_id: BookId) -> None:
        key = (BookShelf.LIBRARY, book_id)
        with self._lock:
            self._queued.pop(key, None)
            current = self._current if self._current is not None and self._current.key == key else None
            loop = self._loop
        if current is None or loop is None:
            return
        loop.call_soon_threadsafe(current.task.cancel)
        if _on_loop(loop):
            # On the loop itself the end cannot be awaited without a deadlock; nothing calls it from there.
            return
        if not current.done.wait(_STOP_TIMEOUT):
            logger.warning("The analysis of book %s did not stop in time.", book_id)

    # ---- The loop ----

    async def run(
        self,
        analyze: Analyze,
        recover: Callable[[], None],
        index: Index | None = None,
        check: Index | None = None,
        index_example: Index | None = None,
    ) -> None:
        """Serves the queue until cancelled (the application stops). recover finds again what a restart cut, first. index, check and
        index_example: the indexing of a book of the library, the check of the vectors of its file, the indexing of an example."""
        with self._lock:
            self._loop = asyncio.get_running_loop()
            self._wake = asyncio.Event()
        try:
            recover()
        except Exception as error:
            # A volume that cannot be read, a file that cannot be written: the queue is served all the same, and a book left over
            # can be retried by hand. Only the kind of error: its message could hold a passage of a book.
            logger.error("The books cut by a restart could not be found again: %s.", type(error).__name__)
        while True:
            next_one = self._next()
            if next_one is None:
                await self._sleep()
                continue
            key, ticket = next_one
            work: Analyze | Index | None
            if ticket.work == _ANALYSIS:
                work = analyze
            elif ticket.work == _CHECK:
                work = check
            else:
                work = index_example if key[0] == BookShelf.EXAMPLES else index
            if work is None:
                self._forget(key, ticket)
                continue
            await self._run_one(work, key, ticket)

    def _next(self) -> tuple[_Key, _Ticket] | None:
        with self._lock:
            while self._waiting:
                key, ticket = self._waiting.popleft()
                if self._queued.get(key) is ticket:
                    return key, ticket
            return None

    async def _sleep(self) -> None:
        wake = self._wake
        if wake is None:
            return
        await wake.wait()
        wake.clear()

    def _forget(self, key: _Key, ticket: _Ticket) -> None:
        with self._lock:
            if self._queued.get(key) is ticket:
                del self._queued[key]

    async def _run_one(self, work: Analyze | Index, key: _Key, ticket: _Ticket) -> None:
        book_id = key[1]
        task: asyncio.Task[Any] = asyncio.create_task(work(book_id))
        current = _Current(key, task)
        with self._lock:
            self._current = current
        what = ticket.work
        logger.info("The %s of book %s started.", what, book_id)
        try:
            await asyncio.wait([task])
        except asyncio.CancelledError:
            # The application stops: the book that was running stays "running" and is interrupted at the next start.
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            raise
        finally:
            with self._lock:
                self._current = None
                if self._queued.get(key) is ticket:
                    del self._queued[key]
            current.done.set()
        self._report(what, book_id, task)

    @staticmethod
    def _report(what: str, book_id: BookId, task: "asyncio.Task[Any]") -> None:
        if task.cancelled():
            # The book was deleted or retried while it ran: nothing more to do for it.
            logger.info("The %s of book %s was stopped.", what, book_id)
            return
        error = task.exception()
        if error is not None:
            # The work turns its own failures into the book's state; this is a disk or a bug.
            logger.error("The %s of book %s could not be recorded: %s.", what, book_id, type(error).__name__)
        elif (failure := task.result()) is not None:
            logger.warning("The %s of book %s stopped: %s.", what, book_id, failure)
        else:
            # A failure of an indexing is written on the book, not here.
            logger.info("The %s of book %s ended.", what, book_id)

    def _signal(self) -> None:
        with self._lock:
            loop, wake = self._loop, self._wake
        if loop is None or wake is None:
            return
        with contextlib.suppress(RuntimeError):  # The loop is closed: the application has stopped.
            loop.call_soon_threadsafe(wake.set)


def _on_loop(loop: asyncio.AbstractEventLoop) -> bool:
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False

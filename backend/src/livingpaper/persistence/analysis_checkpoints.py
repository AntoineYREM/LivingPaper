"""Where an analysis keeps its steps: data/analysis.db, a SQLite file written by LangGraph's checkpointer (the analysis steps of
the books' JSON files in .NET). It holds the notes of the analyses that are not done, never the text of a book, and is not part of
any export: deleting it only makes the analyses that failed start over."""

import asyncio
import sqlite3
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from livingpaper.domain.book import BookId

FILE_NAME = "analysis.db"


@asynccontextmanager
async def open_checkpointer(data_directory: Path) -> AsyncIterator[AsyncSqliteSaver]:
    """The checkpointer of the running analyses, open as long as the application runs, on its event loop."""
    await asyncio.to_thread(data_directory.mkdir, parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(data_directory / FILE_NAME)) as saver:
        await saver.setup()
        yield saver


class SqliteAnalysisSteps:
    """Deletes the steps of a book from any thread (a page deletes a book outside the event loop), through a connection of its own:
    SQLite lets it write beside the checkpointer of the analyses."""

    def __init__(self, data_directory: Path) -> None:
        self.path = data_directory / FILE_NAME
        self._lock = threading.Lock()

    def forget(self, book_id: BookId) -> None:
        with self._lock:
            if not self.path.exists():
                return
            connection = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
            try:
                saver = SqliteSaver(connection)
                saver.setup()
                saver.delete_thread(str(book_id))
            finally:
                connection.close()

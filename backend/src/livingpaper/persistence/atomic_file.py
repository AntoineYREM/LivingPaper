"""Writing a file so that a crash never leaves it half written, and reading it while another thread may be replacing it.

On Windows a file that is open cannot be replaced, and a file being replaced cannot be opened: the analysis, which writes the book at
each step, would fail whenever the page reads it to show the progress, or the other way round. Every read and every replacement of
a file of the application goes through the same lock, so they take turns; a read takes a few milliseconds. The locks are shared by a
few dozen stripes chosen from the path: two files may share one, which only makes them wait a little, and there is nothing to clean
up when a book is deleted."""

import os
import threading
import time
import uuid
import zlib
from pathlib import Path

_STRIPES = 64
_GATES = [threading.Lock() for _ in range(_STRIPES)]


def _gate_of(path: Path) -> threading.Lock:
    key = os.path.normcase(str(path.resolve()))
    return _GATES[zlib.crc32(key.encode()) % _STRIPES]


def read_bytes(path: Path) -> bytes:
    with _gate_of(path):
        return path.read_bytes()


def write_atomically(path: Path, content: bytes) -> None:
    """Writes to a temporary file in the same folder, then renames it over the target. A crash in the middle leaves the previous
    file intact (the rename is atomic on one volume) and, at worst, a stray .tmp file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        with _gate_of(path):
            _replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def delete_if_exists(path: Path) -> None:
    with _gate_of(path):
        path.unlink(missing_ok=True)


def _replace(temporary: Path, path: Path) -> None:
    """On Windows the rename can still fail for a moment while another program (an antivirus, a backup) holds the target open: it
    is tried a few times, a few milliseconds apart, before the failure is reported."""
    attempts = 10
    for attempt in range(1, attempts + 1):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == attempts or path.is_dir():
                raise
            time.sleep(0.01 * attempt)

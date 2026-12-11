"""What the commands share: the error a user can fix, the reading of the JSON files of evals/, the lengths counted as .NET counts
them, the numbers written as the .NET tool wrote them, and the folders of the repository."""

import json
from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from livingpaper.domain.limits import text_length


class EvalError(Exception):
    """Something the user can fix (a wrong file, a model that does not exist, a missing option). Its message is shown as it is, so
    it never contains a key, an address or a passage of a conversation."""


# ---- Files ----


def read_json_file(path: Path, what: str, max_bytes: int, missing: str | None = None) -> Any:
    """The content of a JSON file of the tool, checked like any file that comes from outside: it exists, it is not too large, it
    is JSON. what names the file in the messages ("questions file")."""
    name = path.name
    if not path.is_file():
        raise EvalError(missing or f"The {what} {name} does not exist.")
    if path.stat().st_size > max_bytes:
        raise EvalError(f"The {what} {name} is too large.")
    try:
        return json.loads(path.read_bytes().decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        raise EvalError(f"The {what} {name} is not valid JSON.") from None


def member(content: Any, name: str) -> Any:
    """A member of a JSON object whatever the case of its name, as the .NET tool read them. None when absent or not an object."""
    if not isinstance(content, Mapping):
        return None
    if name in content:
        return content[name]
    lowered = name.lower()
    return next((value for key, value in content.items() if isinstance(key, str) and key.lower() == lowered), None)


def text_of(content: Any, name: str) -> str | None:
    value = member(content, name)
    return value if isinstance(value, str) else None


def whole_of(content: Any, name: str) -> int | None:
    value = member(content, name)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def number_of(content: Any, name: str) -> float | None:
    value = member(content, name)
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def cut(text: str, maximum: int) -> str:
    """The first maximum UTF-16 units of a text (a character cut in two is dropped)."""
    if text_length(text) <= maximum:
        return text
    return text.encode("utf-16-le")[: 2 * maximum].decode("utf-16-le", errors="ignore")


def is_blank(text: str | None) -> bool:
    return text is None or not text.strip()


# ---- Numbers ----


def added(values: Iterable[float]) -> float:
    """The numbers added one after the other, as .NET adds them: sum() of Python compensates the rounding errors since 3.12, and
    an average of 4.125000000000001 (written 4.13) would become 4.125 (written 4.12)."""
    total = 0.0
    for value in values:
        total += value
    return total


def fixed(value: float, decimals: int) -> str:
    """value.ToString("F2") of .NET: the exact value of the number, a tie to the even digit, as Python formats it."""
    return f"{value:.{decimals}f}"


def _rounded(value: float, decimals: int) -> Decimal:
    # The custom formats of .NET round the number written with 15 significant digits, a tie away from zero.
    return Decimal(format(value, ".15g")).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def plain(value: float, decimals: int = 2) -> str:
    """value.ToString("0.##") (or "0.###" with decimals=3) of .NET: no useless zero at the end."""
    text = format(_rounded(value, decimals), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    # A negative number that rounds to nothing keeps its sign, as in .NET ("-0").
    return text


def signed(value: float, decimals: int = 2) -> str:
    """value.ToString("+0.00;-0.00;0.00") of .NET: a sign always, and 0.00 for what rounds to nothing."""
    rounded = _rounded(abs(value), decimals)
    if rounded == 0:
        return format(rounded, "f")
    return ("+" if value > 0 else "-") + format(rounded, "f")


# ---- Folders ----


def find_in_repository(relative_path: str, start: Path | None = None) -> Path | None:
    """A file or a folder of the repository (evals/judge.json, examples), found by going up from the current folder, then from the
    folder of the tool, so the command works from the root of the repository or from anywhere below it."""
    # With a start given, only upward from it: the answer must not depend on where the tool is installed.
    starts = [start] if start is not None else [Path.cwd(), Path(__file__).resolve().parent]
    for first in starts:
        for folder in (first, *first.parents):
            candidate = folder / relative_path
            if candidate.exists():
                return candidate
    return None


def evals_folder() -> Path:
    """evals/ of the repository, or ./evals when the tool is run from elsewhere."""
    return find_in_repository("evals") or Path.cwd() / "evals"


def run_folders() -> list[Path]:
    folder = evals_folder()
    return [folder / "runs", folder / "published"]


def data_folder(configured: str | None, current: Path) -> Path:
    """Which data folder to read the language models from, so the tool shows the same list as the Settings page without being told:
    1. DATA_DIRECTORY when set; 2. ./data of the current folder when it holds settings.json; 3. the data folder of the site in the
    repository (backend/data, where `uv run livingpaper` keeps it), found by going up; 4. ./data, as the site would."""
    if not is_blank(configured):
        return Path(configured or "").resolve()
    local = current / "data"
    if (local / "settings.json").is_file():
        return local
    site = find_in_repository("backend/data/settings.json", current)
    return site.parent if site is not None else local


def locate_run(name_or_path: str, folders: list[Path]) -> Path:
    """A run file from what the user typed: the path of a file, or the id of a run (its file name) in the folders of the runs."""
    if Path(name_or_path).is_file():
        return Path(name_or_path)
    # An id is a file name, not a path: it can never lead out of the folders.
    if "/" in name_or_path or "\\" in name_or_path or ".." in name_or_path:
        raise EvalError(f"No run file {name_or_path}: give the path of an existing file, or the id of a run (no folder in it).")
    file_name = name_or_path if name_or_path.lower().endswith(".json") else name_or_path + ".json"
    for folder in folders:
        candidate = folder / file_name
        if candidate.is_file():
            return candidate
    raise EvalError(
        f"No run {name_or_path} was found in {' or '.join(str(folder) for folder in folders)}. Give the path of a run file, or the id "
        "of a saved run."
    )

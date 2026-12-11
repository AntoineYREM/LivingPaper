"""The `latency` command (RunLatency, LatencyWriter, LatencyFile and LatencyCommand in .NET): reads the runs, asks Langfuse how long
the model of the chat took for each of them (it reads, it writes nothing there), prints the figures and, with --out, keeps them in a
JSON file. The figures are in seconds, with two decimals."""

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TextIO

from livingpaper.evals.files import (
    EvalError,
    added,
    fixed,
    is_blank,
    locate_run,
    member,
    number_of,
    read_json_file,
    run_folders,
    text_of,
    whole_of,
)
from livingpaper.evals.langfuse_api import ChatTiming, LangfuseApi
from livingpaper.evals.options import LatencyOptions
from livingpaper.evals.records import RunRecord, load_run
from livingpaper.infrastructure.langfuse_tracing import LangfuseOptions, LangfuseSettingsError, read_langfuse_options

MAX_FILE_BYTES = 1_048_576
# The calls are looked for from a little before the first run started, to forgive a clock that is not quite the same.
_MARGIN = timedelta(minutes=1)


@dataclass(frozen=True)
class RunLatency:
    """The time the model of the chat took to answer in one run. answers is the number of answers of the run; calls the number of
    timed calls found (a retried answer counts more than once)."""

    run_id: str
    label: str | None
    model: str
    dataset: str
    answers: int
    calls: int
    mean_seconds: float
    median_seconds: float
    p90_seconds: float
    mean_first_token_seconds: float | None
    first_token_calls: int

    @staticmethod
    def of(run: RunRecord, timings: Sequence[ChatTiming]) -> "RunLatency | None":
        """The calls of a run are those of its model that started while it ran. None when there are none: the run was not sent to
        Langfuse, or the keys are of another project."""
        calls = [
            timing for timing in timings if timing.model == run.chat.model and run.started_at <= timing.start <= run.finished_at
        ]
        if not calls:
            return None
        seconds = sorted(call.latency_seconds for call in calls)
        first = [call.first_token_seconds for call in calls if call.first_token_seconds is not None]
        count = len(seconds)
        median = seconds[count // 2] if count % 2 == 1 else (seconds[count // 2 - 1] + seconds[count // 2]) / 2
        return RunLatency(
            run.id,
            run.label,
            run.chat.model,
            run.dataset,
            len(run.results),
            count,
            added(seconds) / count,
            median,
            seconds[math.floor(0.9 * (count - 1))],
            added(first) / len(first) if first else None,
            len(first),
        )


def write_latencies(out: TextIO, latencies: Sequence[RunLatency], without_data: Sequence[str]) -> None:
    out.write("Time to answer, from the calls recorded in Langfuse (seconds, the judge is not counted):\n")
    out.write("\n")
    width = max([len("Model"), *(len(latency.model) for latency in latencies)])
    out.write(f"{'Model'.ljust(width)}  {'Label':<14}  Answers  Calls    Mean  Median     P90  First text\n")
    for latency in latencies:
        first = fixed(latency.mean_first_token_seconds, 2) if latency.mean_first_token_seconds is not None else "-"
        out.write(
            f"{latency.model.ljust(width)}  {latency.label or '-':<14}  {latency.answers:>7}  {latency.calls:>5}  "
            f"{fixed(latency.mean_seconds, 2):>6}  {fixed(latency.median_seconds, 2):>6}  {fixed(latency.p90_seconds, 2):>6}  "
            f"{first:>10}\n"
        )
    for run_id in without_data:
        out.write("\n")
        out.write(f"No timing found in Langfuse for {run_id}: it was not sent there, or this is another project.\n")


def latencies_to_json(latencies: Sequence[RunLatency], measured_at: datetime) -> str:
    """The same figures for a file kept in the repository. It holds no key, no address and no text: the id of each run, its model
    and numbers."""
    content = {
        "schemaVersion": 1,
        "measuredAt": measured_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "source": "Langfuse: the calls named chat-reply, in the environment experiment. Seconds. The judge is not counted.",
        "runs": [
            {
                "runId": latency.run_id,
                "label": latency.label,
                "model": latency.model,
                "dataset": latency.dataset,
                "answers": latency.answers,
                "calls": latency.calls,
                "meanSeconds": round(latency.mean_seconds, 2),
                "medianSeconds": round(latency.median_seconds, 2),
                "p90Seconds": round(latency.p90_seconds, 2),
                "meanFirstTextSeconds": round(latency.mean_first_token_seconds, 2)
                if latency.mean_first_token_seconds is not None
                else None,
                "callsWithFirstText": latency.first_token_calls,
            }
            for latency in latencies
        ],
    }
    return json.dumps(content, ensure_ascii=False, indent=2)


@dataclass(frozen=True)
class LatencyEntry:
    """One line of evals/published/latency.json, as the charts need it."""

    run_id: str
    model: str
    dataset: str
    mean_seconds: float
    first_text_seconds: float | None


def read_latency_file(path: Path) -> list[LatencyEntry]:
    name = path.name
    missing = f"The times file {name} does not exist: make it with the command latency and --out."
    content = read_json_file(path, "times file", MAX_FILE_BYTES, missing=missing)
    runs = member(content, "runs")
    if whole_of(content, "schemaVersion") != 1 or not isinstance(runs, list):
        raise EvalError(f'The times file {name} must have "schemaVersion": 1 and a list of runs.')
    entries: list[LatencyEntry] = []
    for run in runs:
        run_id, model, dataset = text_of(run, "runId"), text_of(run, "model"), text_of(run, "dataset")
        if is_blank(run_id) or is_blank(model) or is_blank(dataset):
            continue
        entries.append(
            LatencyEntry(
                run_id or "",
                model or "",
                dataset or "",
                number_of(run, "meanSeconds") or 0.0,
                number_of(run, "meanFirstTextSeconds"),
            )
        )
    return entries


async def run_latency(
    options: LatencyOptions, out: TextIO, environment: Mapping[str, str], api: LangfuseApi | None = None
) -> int:
    folders = run_folders()
    runs = [load_run(locate_run(name, folders)) for name in options.runs]
    if api is None:
        api = LangfuseApi(_read_options(environment))
    try:
        timings = await api.chat_timings(min(run.started_at for run in runs) - _MARGIN)
    finally:
        await api.aclose()
    latencies: list[RunLatency] = []
    without_data: list[str] = []
    for run in runs:
        latency = RunLatency.of(run, timings)
        if latency is None:
            without_data.append(run.id)
        else:
            latencies.append(latency)
    write_latencies(out, latencies, without_data)
    if options.out_path is not None and latencies:
        _write(options.out_path, latencies_to_json(latencies, datetime.now(UTC)) + "\n")
        out.write("\n")
        out.write(f"Written: {options.out_path}\n")
    return 0 if latencies else 1


def _write(path: str, text: str) -> None:
    Path(path).write_text(text, encoding="utf-8", newline="\n")


def _read_options(environment: Mapping[str, str]) -> LangfuseOptions:
    try:
        options = read_langfuse_options(environment)
    except LangfuseSettingsError as error:
        raise EvalError(str(error)) from None
    if options is None:
        raise EvalError(
            "latency reads Langfuse: set LANGFUSE_BASE_URL, LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY (shell or .env)."
        )
    return options

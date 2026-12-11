"""The entry point of the evaluation tool (Program.cs in .NET): `uv run livingpaper-evals run|compare|latency|charts`. See
docs/evals.md. Exit codes: 0 done, 1 nothing could be graded (or drawn, or timed), 2 something to fix (message shown), 130 stopped
with Ctrl+C."""

import asyncio
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from dotenv import dotenv_values

from livingpaper.evals.charts import run_charts
from livingpaper.evals.compare import run_compare
from livingpaper.evals.files import EvalError, find_in_repository
from livingpaper.evals.latency import run_latency
from livingpaper.evals.options import (
    CHARTS_USAGE,
    COMPARE_USAGE,
    LATENCY_USAGE,
    RUN_USAGE,
    parse_charts,
    parse_compare,
    parse_latency,
    parse_run,
)
from livingpaper.evals.providers import ConsoleTerminal
from livingpaper.evals.run_command import run_evaluation


def environment(current: Path | None = None) -> Mapping[str, str]:
    """The variables of the shell, and those of the .env file of the repository (found by going up) that the shell does not set, as
    the site reads them in development: the keys of Langfuse, EVAL_CHAT_PROVIDER..."""
    variables: dict[str, str] = {}
    dotenv = find_in_repository(".env", current or Path.cwd())
    if dotenv is not None and dotenv.is_file():
        variables.update({name: value for name, value in dotenv_values(dotenv).items() if value is not None})
    variables.update(os.environ)
    return variables


async def _main(args: Sequence[str]) -> int:
    command = args[0] if args else None
    if command == "compare":
        compare = parse_compare(args)
        if compare.show_help:
            print(COMPARE_USAGE)
            return 0
        return run_compare(compare, sys.stdout)
    if command == "charts":
        charts = parse_charts(args)
        if charts.show_help:
            print(CHARTS_USAGE)
            return 0
        return run_charts(charts, sys.stdout)
    variables = environment()
    if command == "latency":
        latency = parse_latency(args)
        if latency.show_help:
            print(LATENCY_USAGE)
            return 0
        return await run_latency(latency, sys.stdout, variables)
    options = parse_run(args, variables.get)
    if options.show_help:
        print(RUN_USAGE)
        return 0
    return await run_evaluation(options, ConsoleTerminal(), variables)


def main() -> None:
    try:
        code = asyncio.run(_main(sys.argv[1:]))
    except EvalError as error:
        print(error, file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        code = 130
    sys.exit(code)

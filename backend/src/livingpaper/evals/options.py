"""The command lines of the four commands (EvalOptions, CompareOptions, LatencyOptions and ChartsOptions in .NET). A repeated,
unknown or incomplete option is an error that says so."""

import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from livingpaper.application.chat_options import MAX_PASSAGES, QueryMode, RagOptions
from livingpaper.evals.files import EvalError, is_blank

COMMAND = "uv run livingpaper-evals"
DEFAULT_REPEATS = 3
MAX_REPEATS = 20
MAX_LABEL_LENGTH = 60
MAX_CEILING = 200_000

RUN_USAGE = f"""Usage: {COMMAND} run [options]

Puts the questions of evals/bovary/questions.json to the character through the real chat, has a judge grade each reply
from 1 to 5, and prints the average by category.

Options:
  --repeats <n>          times each question is asked (1 to 20, default 3)
  --chat <name>          language model of the character, by its name on the Settings page
  --judge <name>         language model of the judge, by its name on the Settings page
  --questions <file>     another questions file (default evals/bovary/questions.json)
  --judge-prompt <file>  another judge prompt (default evals/judge.json)
  --prompts-file <file>  another prompts file for the chat (default: prompts.json of the data folder), to try a change of prompt
  --label <text>         a short name for this run (for example "rule-no-ai"), kept in the run file and shown by compare
  --max-tokens <n>       ceiling on the length of every reply, thinking included (default: none). Useful with an expensive model on
                         OpenRouter, which sets aside the cost of the longest reply first; not for OpenAI's own newest models
  --local-only           keep the run in evals/runs/ only, even when Langfuse is configured
  --book-data <folder>   a data folder whose library holds the book (books/ and rag.db), instead of examples/
  --embedding <name>     search the passages of the book with this model for vectorization (its name on the Settings page);
                         without it the character gets the whole story. Needs --book-data, with the book indexed by it
  --embedding-url <url>  address of a server that asks for no key: --embedding is then the name of its model
  --query-mode <mode>    recent (default), rewrite, last or tool: how the search is written, as RAG_QUERY_MODE for the site
  --passages <n>         passages given to the character, 1 to 10 (default 4), as RAG_PASSAGES
  --help                 this text

Every run is saved in evals/runs/ (not committed: it holds the replies). With the LANGFUSE_* variables set (shell or .env) it
is also sent to Langfuse: the dataset, one trace per answer, and the grades as scores.

Without --chat and --judge the tool shows the list of models and asks. In a script, name them here or with
EVAL_CHAT_PROVIDER and EVAL_JUDGE_PROVIDER. The data folder is DATA_DIRECTORY (default: the one of the site, backend/data)."""

COMPARE_USAGE = f"""Usage: {COMMAND} compare <run A> <run B> [--prices <file>]

Compares two runs made on the same questions: the average by category, the questions that differ most, the tokens and the cost.
B is read as the candidate and A as the baseline: a positive difference means B did better.

A run is the path of a run file, or its id (the name of the file in evals/runs/ or evals/published/, with or without .json).
--prices <file>   another price file than evals/prices.json (USD per million tokens, by model)
--help            this text"""

LATENCY_USAGE = f"""Usage: {COMMAND} latency <run> [<run> ...] [--out <file>]

Shows how long the model of the chat took to answer in each run, as Langfuse recorded it: the mean, the median and the slowest tenth of
the answers, and the mean time until the first text appeared. The judge is not counted. It needs the runs to have been sent to Langfuse
(LANGFUSE_* in the shell or in .env), and reads from it only.

A run is the path of a run file, or its id (the name of the file in evals/runs/ or evals/published/, with or without .json).
--out <file>   also write the figures as JSON (for example evals/published/latency.json)
--help         this text

The figures depend on the network between you and the provider and on how busy the provider was: they are orders of magnitude, measured
where and when the run was made."""

CHARTS_USAGE = f"""Usage: {COMMAND} charts [--out <folder>]

Draws the charts of evals/README.md from the published runs (evals/published/), their times (evals/published/latency.json) and the prices
(evals/prices.json): the grade before and after the change of prompt, the grade against the price, and the time to answer. Each chart is
written twice, as an SVG for a light page and for a dark one, so GitHub shows the one that matches its theme.

--out <folder>   where to write them (default docs/images/evals)
--help           this text

The "before" and "after" runs are those made with the chat prompts of evals/prompts/baseline.json and of evals/prompts/published.json,
told apart by the signature kept in each run file. The charts keep showing these published runs when the default prompts change."""

_RUN_VALUES = (
    "--repeats",
    "--chat",
    "--judge",
    "--questions",
    "--judge-prompt",
    "--prompts-file",
    "--label",
    "--max-tokens",
    "--book-data",
    "--embedding",
    "--embedding-url",
    "--query-mode",
    "--passages",
)
_SEARCH_OPTIONS = ("--embedding", "--embedding-url", "--query-mode", "--passages")


def _wants_help(args: Sequence[str]) -> bool:
    return "--help" in args or "-h" in args


def _blank_to_none(value: str | None) -> str | None:
    return None if is_blank(value) else (value or "").strip()


def _whole(text: str, low: int, high: int) -> int | None:
    return int(text) if text.isascii() and text.isdigit() and low <= int(text) <= high else None


@dataclass(frozen=True)
class RetrievalOptions:
    """How the passages of the book are searched. embedding is the name of a model of the Settings page; with embedding_url it is
    the model of a server that asks for no key (a local one), which the site does not need to have saved."""

    embedding: str
    embedding_url: str | None
    mode: QueryMode
    passages: int


@dataclass(frozen=True)
class RunOptions:
    show_help: bool
    repeats: int = DEFAULT_REPEATS
    questions_path: str | None = None
    judge_prompt_path: str | None = None
    chat_provider: str | None = None
    judge_provider: str | None = None
    local_only: bool = False
    prompts_path: str | None = None
    label: str | None = None
    max_output_tokens: int | None = None
    book_data_path: str | None = None
    retrieval: RetrievalOptions | None = None


def parse_run(args: Sequence[str], environment: Callable[[str], str | None]) -> RunOptions:
    """The first argument must be "run" (or --help)."""
    if not args or _wants_help(args):
        return RunOptions(show_help=True)
    if args[0] != "run":
        raise EvalError(f"Unknown command '{args[0]}'. The commands are run, compare, latency and charts.")
    values: dict[str, str] = {}
    local_only = False
    index = 1
    while index < len(args):
        option = args[index]
        if option == "--local-only":
            local_only = True
            index += 1
            continue
        if option not in _RUN_VALUES:
            raise EvalError(f"Unknown option '{option}'. Use --help to see the options.")
        if index + 1 >= len(args):
            raise EvalError(f"The option {option} needs a value.")
        if option in values:
            raise EvalError(f"The option {option} is given twice.")
        values[option] = args[index + 1]
        index += 2

    repeats = DEFAULT_REPEATS
    if "--repeats" in values:
        parsed = _whole(values["--repeats"], 1, MAX_REPEATS)
        if parsed is None:
            raise EvalError(f"--repeats must be a whole number from 1 to {MAX_REPEATS}.")
        repeats = parsed

    label = values["--label"].strip() if "--label" in values else None
    if label is not None and (not label or len(label) > MAX_LABEL_LENGTH or any(unicodedata.category(c) == "Cc" for c in label)):
        raise EvalError(f"--label must be a short text of 1 to {MAX_LABEL_LENGTH} characters.")

    ceiling: int | None = None
    if "--max-tokens" in values:
        ceiling = _whole(values["--max-tokens"], 1, MAX_CEILING)
        if ceiling is None:
            raise EvalError(f"--max-tokens must be a whole number from 1 to {MAX_CEILING}.")

    book_data = values.get("--book-data")
    return RunOptions(
        show_help=False,
        repeats=repeats,
        questions_path=values.get("--questions"),
        judge_prompt_path=values.get("--judge-prompt"),
        chat_provider=values.get("--chat") or _blank_to_none(environment("EVAL_CHAT_PROVIDER")),
        judge_provider=values.get("--judge") or _blank_to_none(environment("EVAL_JUDGE_PROVIDER")),
        local_only=local_only,
        prompts_path=values.get("--prompts-file"),
        label=label,
        max_output_tokens=ceiling,
        book_data_path=book_data,
        retrieval=_read_retrieval(values, book_data),
    )


def _read_retrieval(values: dict[str, str], book_data: str | None) -> RetrievalOptions | None:
    embedding = _blank_to_none(values.get("--embedding"))
    if embedding is None:
        alone = next((option for option in _SEARCH_OPTIONS if option in values), None)
        if alone is not None:
            raise EvalError(f"{alone} is about the search of passages: it needs --embedding <name>.")
        return None
    if book_data is None:
        raise EvalError("--embedding needs --book-data <folder>: the books of examples/ have no passages.")
    url = values.get("--embedding-url")
    if url is not None:
        try:
            parts = urlsplit(url)
            valid = parts.scheme in ("http", "https") and bool(parts.hostname)
        except ValueError:
            valid = False
        if not valid:
            raise EvalError("--embedding-url must be an http or https address, for example http://localhost:11434/v1.")
    defaults = RagOptions()
    mode = defaults.mode
    if "--query-mode" in values:
        try:
            mode = QueryMode(values["--query-mode"].lower())
        except ValueError:
            raise EvalError("--query-mode must be rewrite, recent, last or tool.") from None
    passages = defaults.passages
    if "--passages" in values:
        parsed = _whole(values["--passages"], 1, MAX_PASSAGES)
        if parsed is None:
            raise EvalError(f"--passages must be a whole number from 1 to {MAX_PASSAGES}.")
        passages = parsed
    return RetrievalOptions(embedding, url, mode, passages)


@dataclass(frozen=True)
class CompareOptions:
    show_help: bool
    run_a: str = ""
    run_b: str = ""
    prices_path: str | None = None


def parse_compare(args: Sequence[str]) -> CompareOptions:
    """Exactly two runs, anywhere among the options."""
    if len(args) < 2 or _wants_help(args):
        return CompareOptions(show_help=True)
    runs: list[str] = []
    prices: str | None = None
    index = 1
    while index < len(args):
        argument = args[index]
        if argument == "--prices":
            if index + 1 >= len(args):
                raise EvalError("The option --prices needs a value.")
            if prices is not None:
                raise EvalError("The option --prices is given twice.")
            prices = args[index + 1]
            index += 2
            continue
        if argument.startswith("--"):
            raise EvalError(f"Unknown option '{argument}'. Use compare --help to see the options.")
        runs.append(argument)
        index += 1
    if len(runs) != 2:
        raise EvalError(f"compare needs exactly two runs, and {len(runs)} were given.")
    return CompareOptions(False, runs[0], runs[1], prices)


@dataclass(frozen=True)
class LatencyOptions:
    show_help: bool
    runs: tuple[str, ...] = ()
    out_path: str | None = None


def parse_latency(args: Sequence[str]) -> LatencyOptions:
    if len(args) < 2 or _wants_help(args):
        return LatencyOptions(show_help=True)
    runs: list[str] = []
    output: str | None = None
    index = 1
    while index < len(args):
        argument = args[index]
        if argument == "--out":
            if index + 1 >= len(args):
                raise EvalError("The option --out needs a value.")
            if output is not None:
                raise EvalError("The option --out is given twice.")
            output = args[index + 1]
            index += 2
            continue
        if argument.startswith("--"):
            raise EvalError(f"Unknown option '{argument}'. Use latency --help to see the options.")
        runs.append(argument)
        index += 1
    if not runs:
        raise EvalError("latency needs at least one run.")
    return LatencyOptions(False, tuple(runs), output)


@dataclass(frozen=True)
class ChartsOptions:
    show_help: bool
    out_folder: str | None = None


def parse_charts(args: Sequence[str]) -> ChartsOptions:
    if _wants_help(args):
        return ChartsOptions(show_help=True)
    folder: str | None = None
    index = 1
    while index < len(args):
        if args[index] != "--out":
            raise EvalError(f"Unknown argument '{args[index]}'. Use charts --help to see the options.")
        if index + 1 >= len(args):
            raise EvalError("The option --out needs a value.")
        if folder is not None:
            raise EvalError("The option --out is given twice.")
        folder = args[index + 1]
        index += 2
    return ChartsOptions(False, folder)

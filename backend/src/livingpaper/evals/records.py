"""A whole run, as it is kept in a file (evals/runs/<id>.json, RunRecord and RunStore in .NET): who answered and who judged, the
tokens, and every try with the text of the question and of the reply. It holds no key and no address: the providers are named by the
name given on the Settings page. The files of the .NET tool are read, and the ones written here are read by it (schemaVersion 1)."""

import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from livingpaper.application.chat_models import UsageMeter
from livingpaper.evals.files import EvalError, member, number_of, read_json_file, text_of, whole_of

SCHEMA_VERSION = 1
MAX_FILE_BYTES = 20 * 1_048_576
_MAX_MODEL_SLUG_LENGTH = 40


@dataclass(frozen=True)
class TokenUsage:
    """The tokens a role (the chat, or the judge) used, as the provider reported them. A provider that reports nothing adds 0."""

    input: int = 0
    cached_input: int = 0
    output: int = 0

    @staticmethod
    def of(meter: UsageMeter) -> "TokenUsage":
        return TokenUsage(meter.input_tokens, meter.cached_input_tokens, meter.output_tokens)


@dataclass(frozen=True)
class TryTrace:
    """What one try was made from and what it cost. query, passages and distances: what was searched and found, None with the whole
    story (or when the search failed). expected_found: whether a phrase of the question is in a passage found; None when nothing was
    to be searched or the question gives no phrase. notices: what the reader would have been told. reply_tokens are those of the
    reply, query_tokens those of the writing of the query."""

    query: str | None
    passages: list[int] | None
    distances: list[float] | None
    expected_found: bool | None
    notices: list[str] | None
    reply_tokens: TokenUsage
    query_tokens: TokenUsage | None
    seconds: float


@dataclass(frozen=True)
class EvalResult:
    """The outcome of one question, one time: a score and its reason, or a failure (reply:<code> when the character could not
    answer, judge:<code> when the judge could not grade). input and reply are kept in the run file, never in a log. trace_id and
    span_id say where the try is in Langfuse. judge_answer is what the judge wrote when it was not a grade."""

    question_id: str
    category: str
    repeat: int
    score: int | None
    reason: str | None
    failure: str | None
    input: str | None = None
    reply: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    judge_answer: str | None = None
    trace: TryTrace | None = None


@dataclass(frozen=True)
class RunModel:
    provider: str
    model: str


@dataclass(frozen=True)
class RunJudge:
    provider: str
    model: str
    prompt_version: str
    score_name: str


@dataclass(frozen=True)
class RunTokens:
    chat: TokenUsage
    judge: TokenUsage


@dataclass(frozen=True)
class RunRetrieval:
    """How the passages of the book were searched during the run; a run with the whole story has none."""

    embedding_model: str
    query_mode: str
    passages: int


@dataclass(frozen=True)
class RunRecord:
    """label: the short name the person gave the run; prompts_hash: the signature of the chat prompts used. Both tell two runs of the
    same model apart when a prompt was changed in between (None in older files)."""

    id: str
    started_at: datetime
    finished_at: datetime
    dataset: str
    book_id: str
    character: str
    repeats: int
    chat: RunModel
    judge: RunJudge
    tokens: RunTokens
    results: list[EvalResult] = field(default_factory=list)
    label: str | None = None
    prompts_hash: str | None = None
    retrieval: RunRetrieval | None = None


def new_run_id(started_at: datetime, chat_model: str) -> str:
    """The time (UTC) and the model: sorted by name, the runs are sorted by date, and the model is readable in a list of files."""
    return f"{started_at.astimezone(UTC):%Y%m%d-%H%M%S}-{_slug(chat_model)}"


def _slug(model: str) -> str:
    """Lowercase letters and digits, the rest a single hyphen: safe in a file name, whatever the name of the model."""
    slug = ""
    for character in model.lower():
        if "a" <= character <= "z" or "0" <= character <= "9":
            slug += character
        elif slug and not slug.endswith("-"):
            slug += "-"
    text = slug.strip("-")
    if len(text) > _MAX_MODEL_SLUG_LENGTH:
        text = text[:_MAX_MODEL_SLUG_LENGTH].strip("-")
    return text or "model"


# ---- Writing ----


def _tokens(usage: TokenUsage) -> dict[str, Any]:
    return {"input": usage.input, "cachedInput": usage.cached_input, "output": usage.output}


def _trace(trace: TryTrace | None) -> dict[str, Any] | None:
    if trace is None:
        return None
    return {
        "query": trace.query,
        "passages": trace.passages,
        "distances": trace.distances,
        "expectedFound": trace.expected_found,
        "notices": trace.notices,
        "replyTokens": _tokens(trace.reply_tokens),
        "queryTokens": _tokens(trace.query_tokens) if trace.query_tokens is not None else None,
        "seconds": trace.seconds,
    }


def run_to_json(record: RunRecord) -> str:
    """Indented, with the accents written as they are: the file is read by people, and the replies are often in French."""
    content = {
        "schemaVersion": SCHEMA_VERSION,
        "id": record.id,
        "startedAt": record.started_at.isoformat(),
        "finishedAt": record.finished_at.isoformat(),
        "dataset": record.dataset,
        "bookId": record.book_id,
        "character": record.character,
        "repeats": record.repeats,
        "chat": {"provider": record.chat.provider, "model": record.chat.model},
        "judge": {
            "provider": record.judge.provider,
            "model": record.judge.model,
            "promptVersion": record.judge.prompt_version,
            "scoreName": record.judge.score_name,
        },
        "tokens": {"chat": _tokens(record.tokens.chat), "judge": _tokens(record.tokens.judge)},
        "results": [
            {
                "questionId": result.question_id,
                "category": result.category,
                "repeat": result.repeat,
                "score": result.score,
                "reason": result.reason,
                "failure": result.failure,
                "input": result.input,
                "reply": result.reply,
                "traceId": result.trace_id,
                "spanId": result.span_id,
                "judgeAnswer": result.judge_answer,
                "trace": _trace(result.trace),
            }
            for result in record.results
        ],
        "label": record.label,
        "promptsHash": record.prompts_hash,
        "retrieval": {
            "embeddingModel": record.retrieval.embedding_model,
            "queryMode": record.retrieval.query_mode,
            "passages": record.retrieval.passages,
        }
        if record.retrieval is not None
        else None,
    }
    return json.dumps(content, ensure_ascii=False, indent=2)


def save_run(folder: Path, record: RunRecord) -> Path:
    """Never overwrites a file: a run with the same id gets "-2", "-3"... at the end of its name."""
    folder.mkdir(parents=True, exist_ok=True)
    data = run_to_json(record).encode("utf-8")
    attempt = 1
    while True:
        path = folder / (f"{record.id}.json" if attempt == 1 else f"{record.id}-{attempt}.json")
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0))
        except FileExistsError:
            attempt += 1
            continue
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
        return path


# ---- Reading ----


class _IncompleteError(Exception):
    pass


def load_run(path: Path) -> RunRecord:
    name = path.name
    content = read_json_file(path, "run file", MAX_FILE_BYTES)
    if whole_of(content, "schemaVersion") != SCHEMA_VERSION:
        raise EvalError(f'The run file {name} must have "schemaVersion": {SCHEMA_VERSION}.')
    try:
        return _record(content)
    except _IncompleteError:
        # A file edited by hand can leave a part out: the missing part is named at once, not found later as a crash.
        raise EvalError(f"The run file {name} is incomplete.") from None
    except (TypeError, ValueError):
        raise EvalError(f"The run file {name} is not valid JSON.") from None


def _needed(value: Any) -> Any:
    if value is None:
        raise _IncompleteError
    return value


def _date(content: Any, key: str) -> datetime:
    text = text_of(content, key)
    if text is None:
        raise ValueError(key)
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _usage(content: Any) -> TokenUsage:
    if content is None:
        raise _IncompleteError
    return TokenUsage(whole_of(content, "input") or 0, whole_of(content, "cachedInput") or 0, whole_of(content, "output") or 0)


def _try_trace(content: Any) -> TryTrace | None:
    if not isinstance(content, dict):
        return None
    passages, distances, notices = member(content, "passages"), member(content, "distances"), member(content, "notices")
    found = member(content, "expectedFound")
    query_tokens = member(content, "queryTokens")
    return TryTrace(
        text_of(content, "query"),
        [int(number) for number in passages] if isinstance(passages, list) else None,
        [float(number) for number in distances] if isinstance(distances, list) else None,
        found if isinstance(found, bool) else None,
        [str(notice) for notice in notices] if isinstance(notices, list) else None,
        _usage(member(content, "replyTokens") or {}),
        _usage(query_tokens) if query_tokens is not None else None,
        number_of(content, "seconds") or 0.0,
    )


def _result(content: Any) -> EvalResult:
    score = whole_of(content, "score")
    return EvalResult(
        _needed(text_of(content, "questionId")),
        text_of(content, "category") or "",
        whole_of(content, "repeat") or 0,
        score,
        text_of(content, "reason"),
        text_of(content, "failure"),
        text_of(content, "input"),
        text_of(content, "reply"),
        text_of(content, "traceId"),
        text_of(content, "spanId"),
        text_of(content, "judgeAnswer"),
        _try_trace(member(content, "trace")),
    )


def _record(content: Any) -> RunRecord:
    run_id = text_of(content, "id")
    chat, judge, tokens, results = (member(content, key) for key in ("chat", "judge", "tokens", "results"))
    if not run_id or not run_id.strip() or chat is None or judge is None or tokens is None or not isinstance(results, list):
        raise _IncompleteError
    retrieval = member(content, "retrieval")
    return RunRecord(
        run_id,
        _date(content, "startedAt"),
        _date(content, "finishedAt"),
        text_of(content, "dataset") or "",
        text_of(content, "bookId") or "",
        text_of(content, "character") or "",
        whole_of(content, "repeats") or 0,
        RunModel(text_of(chat, "provider") or "", text_of(chat, "model") or ""),
        RunJudge(
            text_of(judge, "provider") or "",
            text_of(judge, "model") or "",
            text_of(judge, "promptVersion") or "",
            text_of(judge, "scoreName") or "",
        ),
        RunTokens(_usage(member(tokens, "chat")), _usage(member(tokens, "judge"))),
        [_result(result) for result in results],
        text_of(content, "label"),
        text_of(content, "promptsHash"),
        RunRetrieval(
            text_of(retrieval, "embeddingModel") or "",
            text_of(retrieval, "queryMode") or "",
            whole_of(retrieval, "passages") or 0,
        )
        if isinstance(retrieval, dict)
        else None,
    )

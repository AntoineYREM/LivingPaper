"""The numbers of a run and the page that shows them (ReportWriter, TraceSummary and GradeCounts in .NET), written as the .NET tool
wrote them. Only what was graded is averaged: a failure is counted and listed, never turned into a score."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TextIO

from livingpaper.evals.files import fixed
from livingpaper.evals.records import EvalResult, TokenUsage, TryTrace

# A reply graded this low or lower is listed with the reason of the judge.
LOW_SCORE = 2


def describe_grades(results: Iterable[EvalResult]) -> str:
    """How many replies got each grade, from 5 to 1. An average hides what changed: an invented fact (1) that becomes "I do not
    remember" (2) and a right answer (5) that becomes "I do not remember" move it in opposite ways."""
    counts: dict[int, int] = {}
    for result in results:
        if result.score is not None:
            counts[result.score] = counts.get(result.score, 0) + 1
    return ", ".join(f"{grade}: {counts.get(grade, 0)}" for grade in range(5, 0, -1))


def describe_tokens(usage: TokenUsage) -> str:
    return f"{usage.input} in ({usage.cached_input} cached), {usage.output} out"


@dataclass(frozen=True)
class TraceSummary:
    """What the replies of a run cost, and how often the search found a passage that holds the answer. Only the tries that have a
    trace count. The tokens are averages for one reply; those of the query count the tries where none was written as zero."""

    tries: int
    reply_input: float
    max_reply_input: int
    reply_output: float
    query_input: float
    query_output: float
    median_seconds: float
    searched: int
    found: int
    rewrite_failed: int
    search_failed: int

    @staticmethod
    def of(results: Iterable[EvalResult]) -> "TraceSummary | None":
        """None when no try has a trace (a run made by an earlier version of the tool)."""
        traces: list[TryTrace] = [result.trace for result in results if result.trace is not None]
        if not traces:
            return None
        seconds = sorted(trace.seconds for trace in traces)
        count = len(traces)
        return TraceSummary(
            count,
            sum(trace.reply_tokens.input for trace in traces) / count,
            max(trace.reply_tokens.input for trace in traces),
            sum(trace.reply_tokens.output for trace in traces) / count,
            sum(trace.query_tokens.input if trace.query_tokens else 0 for trace in traces) / count,
            sum(trace.query_tokens.output if trace.query_tokens else 0 for trace in traces) / count,
            (seconds[(count - 1) // 2] + seconds[count // 2]) / 2,
            sum(1 for trace in traces if trace.expected_found is not None),
            sum(1 for trace in traces if trace.expected_found is True),
            sum(1 for trace in traces if "RewriteFailed" in (trace.notices or [])),
            sum(1 for trace in traces if "SearchFailed" in (trace.notices or [])),
        )

    def write(self, out: TextIO, indent: str) -> None:
        out.write(
            f"{indent}prompt of the reply: {fixed(self.reply_input, 0)} tokens on average, {self.max_reply_input} at most; reply: "
            f"{fixed(self.reply_output, 0)} tokens\n"
        )
        if self.query_input > 0 or self.query_output > 0:
            out.write(
                f"{indent}writing of the search query: {fixed(self.query_input, 0)} tokens in, {fixed(self.query_output, 0)} out\n"
            )
        out.write(f"{indent}time of a reply: {fixed(self.median_seconds, 1)} s (median)\n")
        if self.searched > 0:
            out.write(
                f"{indent}expected passage found: {self.found} of {self.searched} ({fixed(100.0 * self.found / self.searched, 0)}%)\n"
            )
        if self.rewrite_failed > 0 or self.search_failed > 0:
            out.write(f"{indent}fallbacks: query not written {self.rewrite_failed}, search failed {self.search_failed}\n")


@dataclass(frozen=True)
class CategorySummary:
    category: str
    scored: int
    failed: int
    average: float
    lowest: int


@dataclass(frozen=True)
class RunSummary:
    categories: list[CategorySummary]
    average: float | None
    scored: int
    failed: int


def summarize(results: Sequence[EvalResult], category_order: Sequence[str]) -> RunSummary:
    categories = list(dict.fromkeys([*category_order, *(result.category for result in results)]))
    summaries: list[CategorySummary] = []
    for category in categories:
        of_category = [result for result in results if result.category == category]
        if not of_category:
            continue
        scores = [result.score for result in of_category if result.score is not None]
        summaries.append(
            CategorySummary(
                category,
                len(scores),
                len(of_category) - len(scores),
                sum(scores) / len(scores) if scores else 0.0,
                min(scores) if scores else 0,
            )
        )
    all_scores = [result.score for result in results if result.score is not None]
    return RunSummary(
        summaries, sum(all_scores) / len(all_scores) if all_scores else None, len(all_scores), len(results) - len(all_scores)
    )


def _average(value: float | None) -> str:
    return "-" if value is None else fixed(value, 2)


def write_report(out: TextIO, summary: RunSummary, results: Sequence[EvalResult], chat: TokenUsage, judge: TokenUsage) -> None:
    width = max([len("Category"), *(len(category.category) for category in summary.categories)])
    out.write("\n")
    out.write(f"{'Category'.ljust(width)}  Graded  Failed  Average  Lowest\n")
    for category in summary.categories:
        average = _average(category.average if category.scored else None)
        lowest = str(category.lowest) if category.scored else "-"
        out.write(f"{category.category.ljust(width)}  {category.scored:>6}  {category.failed:>6}  {average:>7}  {lowest:>6}\n")
    out.write("\n")
    out.write(f"Average: {_average(summary.average)} ({summary.scored} graded, {summary.failed} failed)\n")
    out.write(f"Replies by grade: {describe_grades(results)}\n")

    low = [result for result in results if result.score is not None and result.score <= LOW_SCORE]
    if low:
        out.write("\n")
        out.write(f"Lowest scores ({LOW_SCORE} or less), with the reason of the judge:\n")
        for result in low:
            out.write(f"  {result.question_id} (try {result.repeat}): {result.score} - {result.reason}\n")

    failed = [result for result in results if result.failure is not None]
    if failed:
        out.write("\n")
        out.write("Not graded:\n")
        for result in failed:
            out.write(f"  {result.question_id} (try {result.repeat}): {result.failure}\n")

    out.write("\n")
    out.write(f"Tokens, chat:  {describe_tokens(chat)}\n")
    out.write(f"Tokens, judge: {describe_tokens(judge)}\n")

    traces = TraceSummary.of(results)
    if traces is not None:
        out.write("\n")
        out.write(f"Per reply ({traces.tries} answered):\n")
        traces.write(out, "  ")

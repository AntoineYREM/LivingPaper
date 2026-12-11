"""The `compare` command (RunComparison, ComparisonWriter and CompareCommand in .NET): reads two run files (nothing is sent anywhere,
Langfuse is not needed) and prints how they differ. A is the baseline, B the candidate: a positive difference means B did better.

Only the questions that both runs have graded are compared, so a failed try never turns into a worse score. Each question counts once:
the tries of a question are averaged, then the differences of the questions are what is averaged and given an interval (a paired
comparison, which does not suffer from the questions being easier or harder than each other)."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from livingpaper.evals.files import added, find_in_repository, fixed, locate_run, run_folders, signed
from livingpaper.evals.options import CompareOptions
from livingpaper.evals.prices import PriceList, read_prices
from livingpaper.evals.records import RunRecord, load_run
from livingpaper.evals.report import TraceSummary, describe_grades, describe_tokens

# Two-sided 95% critical values of Student's t for 1 to 30 degrees of freedom; beyond, the normal 1.96 is close enough.
_STUDENT_T95 = (
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
    2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
    2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042,
)  # fmt: skip
_BIGGEST_SHOWN = 5


@dataclass(frozen=True)
class CategoryDelta:
    category: str
    questions: int
    average_a: float
    average_b: float

    @property
    def delta(self) -> float:
        return self.average_b - self.average_a


@dataclass(frozen=True)
class QuestionDelta:
    question_id: str
    category: str
    mean_a: float
    mean_b: float

    @property
    def delta(self) -> float:
        return self.mean_b - self.mean_a


@dataclass(frozen=True)
class Interval:
    """The mean of the differences (B - A) over the questions, with the interval in which the real mean difference is, in 95 cases
    out of 100 if the questions are a fair sample. n is the number of questions."""

    mean: float
    low: float
    high: float
    n: int

    @property
    def excludes_zero(self) -> bool:
        return self.low > 0 or self.high < 0


@dataclass(frozen=True)
class RunComparison:
    a: RunRecord
    b: RunRecord
    warnings: list[str]
    categories: list[CategoryDelta]
    questions: list[QuestionDelta]
    overall: Interval | None


def _means_by_question(run: RunRecord) -> dict[str, tuple[str, float]]:
    grouped: dict[str, list[tuple[str, int]]] = {}
    for result in run.results:
        if result.score is not None:
            grouped.setdefault(result.question_id, []).append((result.category, result.score))
    return {key: (values[0][0], sum(score for _, score in values) / len(values)) for key, values in grouped.items()}


def compare_runs(a: RunRecord, b: RunRecord) -> RunComparison:
    means_a, means_b = _means_by_question(a), _means_by_question(b)
    questions = [
        QuestionDelta(question_id, means_a[question_id][0], means_a[question_id][1], means_b[question_id][1])
        for question_id in dict.fromkeys(result.question_id for result in a.results)
        if question_id in means_a and question_id in means_b
    ]
    categories: list[CategoryDelta] = []
    for category in dict.fromkeys([*(result.category for result in a.results), *(result.category for result in b.results)]):
        of_category = [question for question in questions if question.category == category]
        if of_category:
            categories.append(
                CategoryDelta(
                    category,
                    len(of_category),
                    added(question.mean_a for question in of_category) / len(of_category),
                    added(question.mean_b for question in of_category) / len(of_category),
                )
            )
    return RunComparison(a, b, _warnings(a, b, questions), categories, questions, _interval(questions))


def biggest(questions: Sequence[QuestionDelta], count: int) -> list[QuestionDelta]:
    """The questions where the runs differ most, the biggest difference first, in either direction."""
    return sorted(questions, key=lambda question: (-abs(question.delta), question.question_id))[:count]


def _interval(questions: list[QuestionDelta]) -> Interval | None:
    if len(questions) < 2:
        return None
    differences = [question.delta for question in questions]
    mean = added(differences) / len(differences)
    variance = added((difference - mean) * (difference - mean) for difference in differences) / (len(differences) - 1)
    standard_error = math.sqrt(variance / len(differences))
    degrees = len(differences) - 1
    critical = _STUDENT_T95[degrees - 1] if degrees <= len(_STUDENT_T95) else 1.96
    return Interval(mean, mean - critical * standard_error, mean + critical * standard_error, len(differences))


def _warnings(a: RunRecord, b: RunRecord, common: list[QuestionDelta]) -> list[str]:
    warnings: list[str] = []
    if a.dataset != b.dataset:
        warnings.append(f"The runs used different datasets ({a.dataset} and {b.dataset}): the comparison is not meaningful.")
    if a.character != b.character:
        warnings.append(f"The runs are about different characters ({a.character} and {b.character}).")
    if a.judge.prompt_version != b.judge.prompt_version:
        warnings.append(
            f"The judge prompt versions differ ({a.judge.prompt_version} and {b.judge.prompt_version}): the grades are not comparable."
        )
    if a.judge.model != b.judge.model:
        warnings.append(
            f"The judges differ ({a.judge.model} and {b.judge.model}): a difference can come from the judge, not from the character."
        )
    # The prompts differing is the point of a test of a change of prompt, and fine when the model is the only thing that differs
    # elsewhere; both changing at once makes a difference impossible to attribute.
    if (
        a.prompts_hash is not None
        and b.prompts_hash is not None
        and a.prompts_hash != b.prompts_hash
        and (a.chat.model != b.chat.model or a.judge.model != b.judge.model)
    ):
        warnings.append(
            f"The chat prompts differ ({a.prompts_hash} and {b.prompts_hash}) and so do the models: a difference cannot be put down "
            "to one or the other."
        )
    if a.repeats != b.repeats:
        warnings.append(
            f"The questions were asked a different number of times each ({a.repeats} and {b.repeats}): the run with fewer tries is "
            "noisier."
        )
    asked = len({result.question_id for result in a.results} | {result.question_id for result in b.results})
    if len(common) < asked:
        warnings.append(
            f"{asked - len(common)} of {asked} questions were not graded in both runs and are left out of the comparison."
        )
    return warnings


# ---- The page ----


def write_comparison(out: TextIO, comparison: RunComparison, prices: PriceList | None) -> None:
    _describe(out, "A", comparison.a)
    _describe(out, "B", comparison.b)
    for warning in comparison.warnings:
        out.write("\n")
        out.write(f"Warning: {warning}\n")
    _write_categories(out, comparison)
    _write_grades(out, comparison)
    _write_biggest(out, comparison)
    _write_cost(out, comparison, prices)
    _write_replies(out, comparison)


def _reading(run: RunRecord) -> str:
    """How the run gave the book to the character."""
    retrieval = run.retrieval
    if retrieval is None:
        return "the whole story"
    return f"{retrieval.passages} passages ({retrieval.embedding_model}), query mode {retrieval.query_mode}"


def _describe(out: TextIO, label: str, run: RunRecord) -> None:
    out.write(f"{label}: {run.id}\n")
    out.write(
        f"   {run.character} answers with {run.chat.provider} ({run.chat.model}); {run.judge.provider} ({run.judge.model}) judges, "
        f"prompt version {run.judge.prompt_version}; {run.repeats} time(s) each.\n"
    )
    if run.label is not None or run.prompts_hash is not None:
        named = "" if run.label is None else f'label "{run.label}"; '
        out.write(f"   {named}chat prompts {run.prompts_hash or 'unknown'}.\n")


def _write_categories(out: TextIO, comparison: RunComparison) -> None:
    width = max([len("Category"), *(len(category.category) for category in comparison.categories)])
    out.write("\n")
    out.write(f"{'Category'.ljust(width)}  Questions       A       B   B - A\n")
    for category in comparison.categories:
        out.write(
            f"{category.category.ljust(width)}  {category.questions:>9}  {fixed(category.average_a, 2):>6}  "
            f"{fixed(category.average_b, 2):>6}  {signed(category.delta):>6}\n"
        )
    out.write("\n")
    overall = comparison.overall
    if overall is None:
        out.write("Overall: fewer than two questions were graded in both runs, so there is no interval to give.\n")
        return
    mean_a = added(question.mean_a for question in comparison.questions) / len(comparison.questions)
    mean_b = added(question.mean_b for question in comparison.questions) / len(comparison.questions)
    out.write(
        f"Overall over {overall.n} questions: A {fixed(mean_a, 2)}, B {fixed(mean_b, 2)}, B - A {signed(overall.mean)} "
        f"(95% interval {signed(overall.low)} to {signed(overall.high)}).\n"
    )
    if overall.excludes_zero:
        direction = "better" if overall.mean > 0 else "worse"
        out.write(
            f"The interval does not include 0: B really looks {direction} than A on these questions (the judge and the questions "
            "chosen still count).\n"
        )
    else:
        out.write(
            "The interval includes 0: the difference could be noise. More questions or more tries would be needed to tell.\n"
        )


def _write_grades(out: TextIO, comparison: RunComparison) -> None:
    """The tries of the questions both runs graded, so that both counts are about the same questions."""
    compared = {question.question_id for question in comparison.questions}
    out.write("\n")
    out.write("Replies by grade:\n")
    for label, run in (("A", comparison.a), ("B", comparison.b)):
        out.write(f"  {label}: {describe_grades(result for result in run.results if result.question_id in compared)}\n")


def _write_biggest(out: TextIO, comparison: RunComparison) -> None:
    shown = [question for question in biggest(comparison.questions, _BIGGEST_SHOWN) if question.delta != 0]
    if not shown:
        return
    out.write("\n")
    out.write("Questions that differ most (mean of the tries):\n")
    for question in shown:
        out.write(
            f"  {question.question_id} ({question.category}): A {fixed(question.mean_a, 1)}, B {fixed(question.mean_b, 1)} "
            f"({signed(question.delta, 1)})\n"
        )


def _write_cost(out: TextIO, comparison: RunComparison, prices: PriceList | None) -> None:
    out.write("\n")
    out.write("Tokens and cost:\n")
    for label, run in (("A", comparison.a), ("B", comparison.b)):
        out.write(
            f"  {label}: chat {describe_tokens(run.tokens.chat)}; judge {describe_tokens(run.tokens.judge)}; {_cost_text(run, prices)}\n"
        )


def _cost_text(run: RunRecord, prices: PriceList | None) -> str:
    if prices is None:
        return "cost: no price file (evals/prices.json)"
    chat = prices.cost_of(run.chat.model, run.tokens.chat)
    judge = prices.cost_of(run.judge.model, run.tokens.judge)
    missing = [model for model, cost in ((run.chat.model, chat), (run.judge.model, judge)) if cost is None]
    if missing or chat is None or judge is None:
        return f"cost: no price for {' and '.join(missing)}"
    return f"cost: {prices.currency} {fixed(chat + judge, 4)} (chat {fixed(chat, 4)}, judge {fixed(judge, 4)})"


def _write_replies(out: TextIO, comparison: RunComparison) -> None:
    for label, run in (("A", comparison.a), ("B", comparison.b)):
        traces = TraceSummary.of(run.results)
        if traces is not None:
            out.write("\n")
            out.write(f"Per reply, {label} ({_reading(run)}):\n")
            traces.write(out, "  ")


def run_compare(options: CompareOptions, out: TextIO) -> int:
    folders = run_folders()
    a = load_run(locate_run(options.run_a, folders))
    b = load_run(locate_run(options.run_b, folders))
    # The prices are optional: without the file the comparison is shown with the tokens only, and says so.
    prices_path = Path(options.prices_path) if options.prices_path is not None else find_in_repository("evals/prices.json")
    prices = read_prices(prices_path) if prices_path is not None else None
    write_comparison(out, compare_runs(a, b), prices)
    return 0

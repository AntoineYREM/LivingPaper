"""Puts each question to the character, as many times as asked, and has each reply graded by the judge (EvalRunner in .NET). One at
a time: simple, and kind to the rate limits of the providers. A reply or a grade that fails is recorded and the run goes on; anything
else is a bug and stops the run. Each try is traced as an item of the experiment when a tracer is given."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from types import TracebackType
from typing import Protocol

from livingpaper.application.character_chat import ChatReplyError
from livingpaper.evals.judge import JudgeError, JudgeVerdict
from livingpaper.evals.questions import EvalQuestion, QuestionSet
from livingpaper.evals.records import EvalResult, TryTrace


@dataclass(frozen=True)
class CharacterAnswer:
    """trace: what the reply was made from and what it cost, when the replier measures it."""

    reply: str
    trace: TryTrace | None = None


class CharacterReplier(Protocol):
    async def reply(self, question: EvalQuestion) -> CharacterAnswer:
        """The character's answer to one question. Raises ChatReplyError when the reply cannot be written."""
        ...


class Judge(Protocol):
    async def grade(self, question: EvalQuestion, reply: str) -> JudgeVerdict:
        """Raises JudgeError when the reply cannot be graded."""
        ...


class ExperimentItem(AbstractContextManager["ExperimentItem"], Protocol):
    """The trace of one try. Everything done while it is open (the answer of the character, the grade of the judge) is a child of
    it. trace_id and span_id: the ids of the trace and of its root span as Langfuse knows them, None when nothing is traced."""

    trace_id: str | None
    span_id: str | None

    def complete(self, reply: str | None, score: int | None, failure: str | None) -> None:
        """The output of the try: the reply and its score, or the failure."""
        ...


class ExperimentTracer(Protocol):
    def begin_item(self, question: EvalQuestion, repeat: int) -> ExperimentItem: ...


class _NoItem:
    trace_id: str | None = None
    span_id: str | None = None

    def complete(self, reply: str | None, score: int | None, failure: str | None) -> None:
        pass

    def __enter__(self) -> "_NoItem":
        return self

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None) -> None:
        return None


class NoExperimentTracer:
    def begin_item(self, question: EvalQuestion, repeat: int) -> ExperimentItem:
        return _NoItem()


def failure_code(error: ChatReplyError) -> str:
    """reply:ModelRefused, as the .NET tool wrote the codes (the page knows them as modelRefused)."""
    code = str(error.failure)
    return "reply:" + code[:1].upper() + code[1:]


class EvalRunner:
    def __init__(self, replier: CharacterReplier, judge: Judge, tracer: ExperimentTracer | None = None) -> None:
        self.replier = replier
        self.judge = judge
        self.tracer = tracer or NoExperimentTracer()

    async def run(
        self, questions: QuestionSet, repeats: int, on_result: Callable[[EvalResult], None] | None = None
    ) -> list[EvalResult]:
        if repeats < 1:
            raise ValueError("A question is asked at least once.")
        results: list[EvalResult] = []
        for question in questions.items:
            for repeat in range(1, repeats + 1):
                result = await self._run_one(question, repeat)
                results.append(result)
                if on_result is not None:
                    on_result(result)
        return results

    async def _run_one(self, question: EvalQuestion, repeat: int) -> EvalResult:
        with self.tracer.begin_item(question, repeat) as item:
            try:
                answer = await self.replier.reply(question)
            except ChatReplyError as error:
                failure = failure_code(error)
                item.complete(None, None, failure)
                return _result(question, repeat, item, None, None, None, failure)
            try:
                verdict = await self.judge.grade(question, answer.reply)
            except JudgeError as error:
                failure = f"judge:{error.code}"
                item.complete(answer.reply, None, failure)
                return _result(question, repeat, item, answer.reply, None, None, failure, error.raw_answer, answer.trace)
            item.complete(answer.reply, verdict.score, None)
            return _result(question, repeat, item, answer.reply, verdict.score, verdict.reason, None, None, answer.trace)


def _result(
    question: EvalQuestion,
    repeat: int,
    item: ExperimentItem,
    reply: str | None,
    score: int | None,
    reason: str | None,
    failure: str | None,
    judge_answer: str | None = None,
    trace: TryTrace | None = None,
) -> EvalResult:
    return EvalResult(
        question.id,
        question.category,
        repeat,
        score,
        reason,
        failure,
        question.input,
        reply,
        item.trace_id,
        item.span_id,
        judge_answer,
        trace,
    )

"""One root span per try, in a trace of its own, with what Langfuse reads to group the traces of a run as an experiment on a dataset
(LangfuseExperimentTracer in .NET, https://langfuse.com/docs/evaluation/experiments): the experiment and the dataset item, passed on to
the calls of the chat and of the judge below it, and on the root span the expected output and the input and output of the try. The
root span is also the observation the scores are attached to.

The SDK sets these attributes itself only in its own run_experiment, which runs the tasks its own way: they are set here with the
same helper, private to the SDK. A version of langfuse that changes it fails the tests of this file."""

import json
from contextlib import ExitStack
from dataclasses import dataclass
from types import TracebackType

from langfuse import Langfuse, LangfuseSpan
from langfuse._client.attributes import LangfuseOtelSpanAttributes
from langfuse._client.propagation import PropagatedExperimentAttributes, _propagate_attributes

from livingpaper.evals.langfuse_api import item_id
from livingpaper.evals.questions import EvalQuestion
from livingpaper.evals.replier import EVAL_TRACE
from livingpaper.infrastructure.langfuse_tracing import EXPERIMENT_ITEM


@dataclass(frozen=True)
class ExperimentContext:
    """What identifies an experiment (one run) in Langfuse: its id and name (the id of the run, also its file name), the dataset it
    runs on, and a few facts (models, prompt version, repeats) shown with it."""

    run_id: str
    dataset_name: str
    dataset_id: str
    description: str
    metadata: dict[str, str]


class LangfuseExperimentTracer:
    def __init__(self, client: Langfuse, context: ExperimentContext) -> None:
        self.client = client
        self.context = context

    def begin_item(self, question: EvalQuestion, repeat: int) -> "ExperimentItem":
        return ExperimentItem(self.client, self.context, question, repeat)


class ExperimentItem:
    def __init__(self, client: Langfuse, context: ExperimentContext, question: EvalQuestion, repeat: int) -> None:
        self.client = client
        self.context = context
        self.question = question
        self.repeat = repeat
        self.trace_id: str | None = None
        self.span_id: str | None = None
        self._stack = ExitStack()
        self._span: LangfuseSpan | None = None

    def __enter__(self) -> "ExperimentItem":
        question, context = self.question, self.context
        span = self._stack.enter_context(
            self.client.start_as_current_observation(name=EXPERIMENT_ITEM, as_type="span", input=question.input)
        )
        self._span = span
        self.trace_id, self.span_id = span.trace_id, span.id
        span._otel_span.set_attributes(
            {
                LangfuseOtelSpanAttributes.EXPERIMENT_DESCRIPTION: context.description,
                LangfuseOtelSpanAttributes.EXPERIMENT_ITEM_EXPECTED_OUTPUT: json.dumps(
                    question.expected_output, ensure_ascii=False
                ),
            }
        )
        experiment = PropagatedExperimentAttributes(
            experiment_id=context.run_id,
            experiment_name=context.run_id,
            experiment_metadata=json.dumps(context.metadata, ensure_ascii=False),
            experiment_dataset_id=context.dataset_id,
            experiment_item_id=item_id(context.dataset_name, question.id),
            experiment_item_metadata=json.dumps({"category": question.category, "repeat": str(self.repeat)}),
            experiment_item_root_observation_id=span.id,
        )
        # On the root span and on everything made under it: the calls of the chat and of the judge.
        self._stack.enter_context(_propagate_attributes(trace_name=EVAL_TRACE, experiment=experiment))
        return self

    def complete(self, reply: str | None, score: int | None, failure: str | None) -> None:
        if self._span is None:
            return
        if reply is not None:
            self._span.update(output=reply)
        if failure is not None:
            self._span.update(level="ERROR", status_message=failure)

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None) -> None:
        self._stack.close()

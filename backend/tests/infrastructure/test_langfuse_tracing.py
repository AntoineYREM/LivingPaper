"""The traces sent to Langfuse, read from an exporter in memory: nothing leaves the machine. The model is the real LangChain adapter
against a fake OpenAI-compatible server, so the callback of Langfuse sees what it sees in the application."""

import asyncio
import itertools
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from livingpaper.application.chat_models import ChatMessage
from livingpaper.application.tracing import NoTracing, merged, traced
from livingpaper.infrastructure.langchain_models import LangChainChatModel
from livingpaper.infrastructure.langfuse_tracing import (
    EXPERIMENT_ITEM,
    LangfuseOptions,
    LangfuseSettingsError,
    LangfuseTracing,
    read_langfuse_options,
)
from tests.infrastructure.test_langchain_models import PROVIDER, completion, served

SECRET_TEXT = "Emma read novels in secret."
_keys = itertools.count()


def tracing(capture_content: bool = False) -> tuple[LangfuseTracing, InMemorySpanExporter]:
    # One public key per test: the SDK keeps one client per key.
    exporter = InMemorySpanExporter()
    options = LangfuseOptions("http://localhost:3000", f"pk-lf-test-{next(_keys)}", "sk-lf-test", capture_content)
    return LangfuseTracing(options, span_exporter=exporter), exporter


def spans_of(lf: LangfuseTracing, exporter: InMemorySpanExporter) -> dict[str, ReadableSpan]:
    lf.flush()
    return {span.name: span for span in exporter.get_finished_spans()}


def complete_traced(lf: LangfuseTracing, metadata: dict[str, str] | None = None) -> None:
    async def call() -> str:
        model = LangChainChatModel(PROVIDER)
        return await model.complete([ChatMessage("user", SECRET_TEXT)])

    with served(lambda request: completion("pong")):  # type: ignore[attr-defined]
        asyncio.run(traced(lf.config("connection-test", metadata=metadata, session_id="ab" * 16), call))


def attributes(span: ReadableSpan) -> dict[str, Any]:
    return dict(span.attributes or {})


# ---- The settings ----


def test_tracing_is_off_while_both_keys_are_empty() -> None:
    assert read_langfuse_options({"LANGFUSE_BASE_URL": "http://localhost:3000", "LANGFUSE_PUBLIC_KEY": " "}) is None


@pytest.mark.parametrize(
    ("variables", "named"),
    [
        ({"LANGFUSE_PUBLIC_KEY": "pk"}, "LANGFUSE_SECRET_KEY"),
        ({"LANGFUSE_SECRET_KEY": "sk"}, "LANGFUSE_PUBLIC_KEY"),
        ({"LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk"}, "LANGFUSE_BASE_URL"),
        ({"LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk", "LANGFUSE_BASE_URL": "ftp://host"}, "LANGFUSE_BASE_URL"),
        ({"LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk", "LANGFUSE_BASE_URL": "localhost"}, "LANGFUSE_BASE_URL"),
        (
            {
                "LANGFUSE_PUBLIC_KEY": "pk",
                "LANGFUSE_SECRET_KEY": "sk",
                "LANGFUSE_BASE_URL": "http://h",
                "LANGFUSE_CAPTURE_CONTENT": "yes",
            },
            "LANGFUSE_CAPTURE_CONTENT",
        ),
    ],
)
def test_a_setting_that_cannot_be_used_is_an_error_that_names_the_variable_not_its_value(
    variables: dict[str, str], named: str
) -> None:
    with pytest.raises(LangfuseSettingsError) as error:
        read_langfuse_options(variables)

    assert named in str(error.value)
    assert "sk" not in str(error.value).replace("LANGFUSE_SECRET_KEY", "")


def test_the_settings_are_read_with_the_address_without_its_last_slash() -> None:
    options = read_langfuse_options(
        {
            "LANGFUSE_PUBLIC_KEY": " pk ",
            "LANGFUSE_SECRET_KEY": "sk",
            "LANGFUSE_BASE_URL": "https://langfuse.example/",
            "LANGFUSE_CAPTURE_CONTENT": "TRUE",
        }
    )

    assert options == LangfuseOptions("https://langfuse.example", "pk", "sk", capture_content=True)
    assert "sk" not in repr(options)


# ---- The traces ----


def test_a_call_is_a_generation_with_its_model_tokens_and_provider_in_a_named_trace() -> None:
    lf, exporter = tracing()

    complete_traced(lf, {"book.id": "madame-bovary"})

    spans = spans_of(lf, exporter)
    call = attributes(spans["llm-call"])
    assert call["langfuse.observation.type"] == "generation"
    assert call["langfuse.observation.model.name"] == "gpt-test"
    assert '"input": 3' in call["langfuse.observation.usage_details"]
    assert call["langfuse.observation.metadata.provider"] == '"Test"'
    assert call["langfuse.trace.name"] == "connection-test"
    assert call["session.id"] == "ab" * 16
    assert call["langfuse.trace.metadata.book.id"] == '"madame-bovary"'


def test_the_prompts_and_replies_are_not_sent_unless_content_is_captured() -> None:
    lf, exporter = tracing(capture_content=False)

    complete_traced(lf)

    sent = " ".join(str(value) for span in spans_of(lf, exporter).values() for value in attributes(span).values())
    assert SECRET_TEXT not in sent
    assert "pong" not in sent


def test_the_prompts_and_replies_are_sent_when_content_is_captured() -> None:
    lf, exporter = tracing(capture_content=True)

    complete_traced(lf)

    call = attributes(spans_of(lf, exporter)["llm-call"])
    assert SECRET_TEXT in call["langfuse.observation.input"]
    assert "pong" in call["langfuse.observation.output"]


def test_the_message_of_an_error_is_never_sent_but_the_root_of_an_experiment_keeps_its_content() -> None:
    lf, exporter = tracing(capture_content=False)

    with lf.client.start_as_current_observation(name=EXPERIMENT_ITEM, input="question") as root:
        root.update(output="reply")
        with lf.client.start_as_current_observation(name="failing", input="secret") as failing:
            failing.update(level="ERROR", status_message="the provider said: sk-upstream")

    spans = spans_of(lf, exporter)
    assert attributes(spans[EXPERIMENT_ITEM])["langfuse.observation.input"] == "question"
    failed = attributes(spans["failing"])
    assert failed["langfuse.observation.level"] == "ERROR"
    assert "langfuse.observation.status_message" not in failed
    assert "langfuse.observation.input" not in failed


def test_without_tracing_the_configuration_is_empty_and_the_work_just_runs() -> None:
    async def work() -> int:
        return 42

    assert NoTracing().config("character-chat", session_id="ab" * 16) == {}
    assert asyncio.run(traced({}, work)) == 42


def test_merged_keeps_the_configurable_part_and_puts_the_metadata_together() -> None:
    config = merged({"configurable": {"thread_id": "b"}, "metadata": {"a": "1"}}, {"metadata": {"b": "2"}, "run_name": "x"})

    assert config == {"configurable": {"thread_id": "b"}, "metadata": {"a": "1", "b": "2"}, "run_name": "x"}

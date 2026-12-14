"""The tracing of the calls to the language models (Langfuse, docs/langfuse.md), as the use cases see it: a port that gives the
configuration to run a graph or a call with, so that every call to a model made inside is recorded under one trace. Off, it gives
nothing and nothing is recorded. Only ids and numbers are given here: never a title, a name or a text."""

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol

from langchain_core.runnables import RunnableConfig, RunnableLambda


class Tracing(Protocol):
    def config(
        self,
        trace_name: str,
        *,
        metadata: Mapping[str, str] | None = None,
        session_id: str | None = None,
        trace_id: str | None = None,
    ) -> RunnableConfig:
        """What a graph or a call is run with to be traced as trace_name. session_id groups the traces of one conversation;
        trace_id puts the call in a trace that exists (32 hexadecimal digits). Empty when tracing is off."""
        ...


class NoTracing:
    def config(
        self,
        trace_name: str,
        *,
        metadata: Mapping[str, str] | None = None,
        session_id: str | None = None,
        trace_id: str | None = None,
    ) -> RunnableConfig:
        return {}


async def traced[T](config: RunnableConfig, work: Callable[[], Awaitable[T]]) -> T:
    """Runs work under config, for calls made outside a graph (a connection test, the judge of the evaluation tool): the calls to
    the models inside are recorded under it. Without tracing, work just runs."""
    if not config:
        return await work()

    async def run(_: None) -> T:
        return await work()

    result: T = await RunnableLambda(run).ainvoke(None, config)
    return result


def merged(base: RunnableConfig, extra: RunnableConfig) -> RunnableConfig:
    """base with what extra adds, its metadata put together (the configurable part of base is kept)."""
    config: dict[str, Any] = {**base, **extra}
    if "metadata" in base or "metadata" in extra:
        config["metadata"] = {**base.get("metadata", {}), **extra.get("metadata", {})}
    return config  # type: ignore[return-value]

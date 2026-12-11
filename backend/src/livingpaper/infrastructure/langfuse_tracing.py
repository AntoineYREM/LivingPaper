"""The traces of the calls to the language models in Langfuse (LangfuseSettings and the exporter in .NET, docs/langfuse.md), with the
Python SDK of Langfuse and its LangChain callback: a graph run with the configuration given here is one trace, its nodes and the
calls to the models inside are its observations, with the model, the tokens, the time to the first piece of a streamed reply.

Off unless both keys are set. What leaves the machine: names, ids, numbers, the name of the provider. The prompts and the replies,
which hold the text of the books and of the conversations, only with LANGFUSE_CAPTURE_CONTENT=true. The message of an error is never
sent: it could repeat what a provider answered."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from langchain_core.runnables import RunnableConfig
from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from langfuse.types import MaskOtelSpansParams, MaskOtelSpansResult, OtelSpanPatch, TraceContext
from opentelemetry.sdk.trace.export import SpanExporter

BASE_URL_VARIABLE = "LANGFUSE_BASE_URL"
PUBLIC_KEY_VARIABLE = "LANGFUSE_PUBLIC_KEY"
SECRET_KEY_VARIABLE = "LANGFUSE_SECRET_KEY"  # noqa: S105 - the name of the variable, not a key
CAPTURE_CONTENT_VARIABLE = "LANGFUSE_CAPTURE_CONTENT"

# The root span of a try of the evaluation tool: its input and output are the question and the reply, evaluation data on a
# public-domain book, sent whatever the setting (docs/evals.md).
EXPERIMENT_ITEM = "experiment-item"

_CONTENT_PREFIXES = ("langfuse.observation.", "langfuse.trace.")
_CONTENT_SUFFIXES = (".input", ".output")
_STATUS_MESSAGE = "langfuse.observation.status_message"


class LangfuseSettingsError(Exception):
    """A setting of Langfuse that cannot be used. The message names the variable, never its value (it could be a secret)."""


@dataclass(frozen=True)
class LangfuseOptions:
    base_url: str
    public_key: str = field(repr=False)
    secret_key: str = field(repr=False)
    capture_content: bool = False


def read_langfuse_options(environment: Mapping[str, str]) -> LangfuseOptions | None:
    """None while both keys are empty, so a .env with the address filled in and no key changes nothing. A half-filled or invalid
    setting is an error rather than ignored: who set the keys wants the traces. The address has no default: the cloud of Langfuse
    would receive the data without having been chosen."""
    public_key = (environment.get(PUBLIC_KEY_VARIABLE) or "").strip()
    secret_key = (environment.get(SECRET_KEY_VARIABLE) or "").strip()
    if not public_key and not secret_key:
        return None
    if not public_key or not secret_key:
        missing = PUBLIC_KEY_VARIABLE if not public_key else SECRET_KEY_VARIABLE
        raise LangfuseSettingsError(f"{missing} is missing: Langfuse needs both keys.")
    text = (environment.get(BASE_URL_VARIABLE) or "").strip()
    if not text:
        raise LangfuseSettingsError(
            f"{BASE_URL_VARIABLE} is required with the Langfuse keys (for example http://localhost:3000)."
        )
    try:
        parts = urlsplit(text)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        valid = False
    if not valid:
        raise LangfuseSettingsError(f"{BASE_URL_VARIABLE} must be an absolute http or https URL.")
    base_url = f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")
    return LangfuseOptions(base_url, public_key, secret_key, _read_capture(environment.get(CAPTURE_CONTENT_VARIABLE)))


def _read_capture(text: str | None) -> bool:
    value = (text or "").strip().lower()
    if not value:
        return False
    if value not in ("true", "false"):
        raise LangfuseSettingsError(f"{CAPTURE_CONTENT_VARIABLE} must be true or false.")
    return value == "true"


def hide_content(capture_content: bool) -> Any:
    """The masking of the spans before they leave: the input and output of every observation unless content is captured (the
    root of a try of the evaluation tool keeps its own), and the message of every error."""

    def mask(*, params: MaskOtelSpansParams) -> MaskOtelSpansResult | None:
        patches: dict[Any, OtelSpanPatch | None] = {}
        for identifier, span in params.spans.items():
            keep_content = capture_content or span.name == EXPERIMENT_ITEM
            hidden = tuple(
                key
                for key in span.attributes
                if (key == _STATUS_MESSAGE and span.name != EXPERIMENT_ITEM)
                or (not keep_content and key.startswith(_CONTENT_PREFIXES) and key.endswith(_CONTENT_SUFFIXES))
            )
            if hidden:
                patches[identifier] = OtelSpanPatch(delete_attributes=hidden)
        return MaskOtelSpansResult(span_patches=patches)

    return mask


class LangfuseTracing:
    """The Tracing of the application, sent to Langfuse. environment: "default" for the site, "experiment" for the evaluation tool,
    so the traces of the real chat stay apart. span_exporter: for the tests, which read the spans instead of sending them."""

    def __init__(self, options: LangfuseOptions, environment: str = "default", span_exporter: SpanExporter | None = None) -> None:
        self.options = options
        self.client = Langfuse(
            public_key=options.public_key,
            secret_key=options.secret_key,
            base_url=options.base_url,
            environment=environment,
            mask_otel_spans=hide_content(options.capture_content),
            span_exporter=span_exporter,
        )

    def config(
        self,
        trace_name: str,
        *,
        metadata: Mapping[str, str] | None = None,
        session_id: str | None = None,
        trace_id: str | None = None,
    ) -> RunnableConfig:
        context: TraceContext | None = {"trace_id": trace_id} if trace_id else None
        handler = CallbackHandler(public_key=self.options.public_key, trace_context=context)
        values: dict[str, Any] = {**(metadata or {}), "langfuse_trace_name": trace_name}
        if session_id:
            values["langfuse_session_id"] = session_id
        return {"callbacks": [handler], "run_name": trace_name, "metadata": values}

    def flush(self) -> None:
        self.client.flush()

    def shutdown(self) -> None:
        self.client.shutdown()

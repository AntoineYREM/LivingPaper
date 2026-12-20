"""The chat and embedding models through LangChain (ChatOpenAI, OpenAIEmbeddings), which speak the OpenAI-compatible API: OpenAI,
OpenRouter, a local server such as Ollama or LM Studio.

The rules of every call to a provider hold (see provider_http.py): no redirect followed, a time limit, and errors that never carry
the body of an HTTP answer, the address or the key. LangChain's own retries are off: the application decides when to try again."""

import asyncio
import math
import time
import weakref
from collections.abc import AsyncIterator
from typing import Any

import httpx2
import openai
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from pydantic import SecretStr

from livingpaper.application.chat_models import (
    ChatFailureKind,
    ChatMessage,
    ChatProviderError,
    ConversationModel,
    EmbeddingModel,
    SearchTool,
    ToolReply,
    UsageMeter,
)
from livingpaper.domain.costs import tokens_from_letters
from livingpaper.domain.providers import LlmProvider
from livingpaper.infrastructure.provider_http import address_of
from livingpaper.infrastructure.retrying_chat_model import RetryingChatModel, RetryingEmbeddingModel

# A key the OpenAI client can send when the provider needs none (a local server): it refuses an empty one.
NO_KEY = "no-key"
DEFAULT_TIMEOUT = 300.0
# A reply far longer, in size or in time, than a reply can be: reading it stops (MaxReplyLength and MaxReplyDuration in .NET).
MAX_REPLY_LETTERS = 1_000_000
MAX_REPLY_SECONDS = 30 * 60.0
# The names of the calls in the traces: the analysis asks for whole replies, the chat streams (the command latency of the evaluation
# tool reads the times of "chat-reply"), and the chat in tool mode first asks whether to search.
COMPLETE_NAME = "llm-call"
STREAM_NAME = "chat-reply"
SEARCH_NAME = "chat-search-decision"


def _base_url(provider: LlmProvider) -> str:
    address = address_of(provider.base_url, "")
    if address is None:
        # The text is not repeated: it may carry a password.
        raise ValueError("The base URL of the model must be an absolute http or https URL.")
    return address.rstrip("/")


# A model is made for each chat message and each analysis: they share the client of their loop, so its connections are reused
# instead of being left open by each model. A client belongs to the loop it was made on (its connections cannot cross loops).
_clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[float, httpx2.AsyncClient]]" = weakref.WeakKeyDictionary()


def _http_client(timeout: float) -> httpx2.AsyncClient:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # Made outside a loop (a script, a test): a client of its own.
        return _new_http_client(timeout)
    clients = _clients.setdefault(loop, {})
    client = clients.get(timeout)
    if client is None or client.is_closed:
        client = clients[timeout] = _new_http_client(timeout)
    return client


def _new_http_client(timeout: float) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(follow_redirects=False, timeout=httpx2.Timeout(timeout, connect=15.0))


async def close_http_clients() -> None:
    """Closes the clients of the running loop: when the application stops."""
    for client in _clients.pop(asyncio.get_running_loop(), {}).values():
        await client.aclose()


def provider_error(error: Exception) -> ChatProviderError:
    """The failure of a call, in terms the application understands. Only the kind and the status are kept."""
    if isinstance(error, openai.ContentFilterFinishReasonError):
        return ChatProviderError(ChatFailureKind.CONTENT_FILTERED, "The content filter of the model stopped the reply.")
    if isinstance(error, openai.LengthFinishReasonError):
        return ChatProviderError(ChatFailureKind.REPLY_TOO_LONG, "The reply of the model went over its length limit.")
    if isinstance(error, openai.APITimeoutError):
        return ChatProviderError(ChatFailureKind.TIMED_OUT, "The model did not answer in time.")
    if isinstance(error, openai.APIConnectionError):
        return ChatProviderError(ChatFailureKind.UNREACHABLE, "The provider could not be reached.")
    if isinstance(error, openai.APIStatusError):
        status = error.status_code
        return ChatProviderError(ChatFailureKind.HTTP, f"The provider answered with HTTP {status}.", status)
    return ChatProviderError(ChatFailureKind.INVALID_RESPONSE, "The provider answered, but not in the format of the API.")


def _to_langchain(message: ChatMessage) -> BaseMessage:
    if message.role == "system":
        return SystemMessage(message.content)
    if message.role == "assistant":
        return AIMessage(message.content)
    return HumanMessage(message.content)


class LangChainChatModel:
    def __init__(self, provider: LlmProvider, timeout: float = DEFAULT_TIMEOUT, max_output_tokens: int | None = None) -> None:
        self.model = ChatOpenAI(
            model=provider.model,
            base_url=_base_url(provider),
            api_key=provider.api_key or NO_KEY,
            max_retries=0,
            timeout=timeout,
            http_async_client=_http_client(timeout),
            stream_usage=True,
            # A ceiling on the length of a reply, thinking included: only the evaluation tool sets one (--max-tokens).
            max_tokens=max_output_tokens,
        )
        self.provider = provider

    def _run(self, name: str) -> RunnableConfig:
        """The name of the call and its provider (the name given on the settings page) for the traces, when tracing is on: the
        callbacks of the graph or the call around come with the context."""
        return {"run_name": name, "metadata": {"provider": self.provider.name}}

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        reached = False
        reply: Any = None
        try:
            reached = True
            reply = await self.model.ainvoke([_to_langchain(message) for message in messages], self._run(COMPLETE_NAME))
        except (openai.OpenAIError, ValueError) as error:
            raise provider_error(error) from None
        finally:
            if usage is not None and reached:
                text = reply.content if reply is not None and isinstance(reply.content, str) else ""
                _count_or_estimate(reply, usage, messages, text)
        text = reply.content if isinstance(reply.content, str) else ""
        if not text.strip():
            raise ChatProviderError(ChatFailureKind.EMPTY_REPLY, "The reply of the model was empty.")
        return text

    async def stream(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> AsyncIterator[str]:
        deadline = time.monotonic() + MAX_REPLY_SECONDS
        length = 0
        finished = False
        # Groq sends the same usage in two chunks: keep the last report and count it once, even if the reply then fails.
        last_usage: Any = None
        written: list[str] = []
        reached = False
        try:
            reached = True
            async for chunk in self.model.astream([_to_langchain(message) for message in messages], self._run(STREAM_NAME)):
                reason = chunk.response_metadata.get("finish_reason")
                # A filtered reply stops with "content_filter", sometimes after a few words: it is not an answer.
                if reason == "content_filter":
                    raise ChatProviderError(
                        ChatFailureKind.CONTENT_FILTERED, "The content filter of the model stopped the reply."
                    )
                finished = finished or bool(reason)
                if chunk.usage_metadata:
                    last_usage = chunk
                text = chunk.content if isinstance(chunk.content, str) else ""
                if not text:
                    continue
                length += len(text)
                written.append(text)
                if length > MAX_REPLY_LETTERS or time.monotonic() > deadline:
                    raise ChatProviderError(ChatFailureKind.REPLY_TOO_LONG, "The reply of the model is too long.")
                yield text
        except GeneratorExit:
            raise
        except (openai.OpenAIError, ValueError) as error:
            raise provider_error(error) from None
        finally:
            if usage is not None and reached:
                _count_or_estimate(last_usage, usage, messages, "".join(written))
        # Without a reason to stop, the connection ended too early: what arrived is only the start of the reply.
        if not finished:
            raise ChatProviderError(ChatFailureKind.STREAM_CUT, "The reply of the model ended before its end.")
        if length == 0:
            raise ChatProviderError(ChatFailureKind.EMPTY_REPLY, "The reply of the model was empty.")

    async def answer_or_search(self, messages: list[ChatMessage], tool: SearchTool, usage: UsageMeter | None = None) -> ToolReply:
        function = {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            },
        }
        reached = False
        reply: Any = None
        try:
            reached = True
            reply = await self.model.bind_tools([function]).ainvoke(
                [_to_langchain(message) for message in messages], self._run(SEARCH_NAME)
            )
        except (openai.OpenAIError, ValueError) as error:
            raise provider_error(error) from None
        finally:
            if usage is not None and reached:
                text = reply.content if reply is not None and isinstance(reply.content, str) else ""
                query = ""
                for call in getattr(reply, "tool_calls", None) or []:
                    found = (call.get("args") or {}).get("query")
                    if isinstance(found, str):
                        query = found
                        break
                _count_or_estimate(reply, usage, messages, text or query)
        for call in getattr(reply, "tool_calls", None) or []:
            asked = (call.get("args") or {}).get("query")
            if call.get("name") == tool.name and isinstance(asked, str) and asked.strip():
                return ToolReply(query=asked.strip())
        text = reply.content if isinstance(reply.content, str) else ""
        if not text.strip():
            raise ChatProviderError(ChatFailureKind.EMPTY_REPLY, "The reply of the model was empty.")
        return ToolReply(text=text)


def _count_or_estimate(reply: Any, usage: UsageMeter, messages: list[ChatMessage], output: str) -> None:
    """The tokens the provider reported, or an estimate from the text when it reported none."""
    before = (usage.input_tokens, usage.output_tokens)
    if reply is not None:
        _count(reply, usage)
    if (usage.input_tokens, usage.output_tokens) == before:
        letters = sum(len(message.content) for message in messages)
        usage.add(tokens_from_letters(letters), 0, tokens_from_letters(len(output)))


def _count(reply: Any, usage: UsageMeter) -> None:
    """The tokens the provider reported, when it did (LangChain's usage_metadata)."""
    metadata = getattr(reply, "usage_metadata", None)
    if not isinstance(metadata, dict):
        return
    details = metadata.get("input_token_details")
    cached = details.get("cache_read", 0) if isinstance(details, dict) else 0

    def whole(value: Any) -> int:
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0

    usage.add(whole(metadata.get("input_tokens")), whole(cached), whole(metadata.get("output_tokens")))


class LangChainEmbeddingModel:
    def __init__(self, provider: LlmProvider, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.model = OpenAIEmbeddings(
            model=provider.model,
            openai_api_base=_base_url(provider),
            openai_api_key=SecretStr(provider.api_key or NO_KEY),
            max_retries=0,
            request_timeout=timeout,
            http_async_client=_http_client(timeout),
            # Send the texts themselves: an OpenAI-compatible server tokenizes them itself (OpenAI's tokens mean nothing to it).
            check_embedding_ctx_length=False,
        )

    async def embed(self, texts: list[str], usage: UsageMeter | None = None) -> list[list[float]]:
        if not texts:
            return []
        try:
            # The OpenAI client LangChain set up, called directly: aembed_documents drops the tokens the provider reports.
            response: Any = await self.model.async_client.create(input=texts, model=self.model.model, encoding_format="float")
            vectors = [list(item.embedding) for item in sorted(response.data, key=lambda item: item.index)]
        except (openai.OpenAIError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise provider_error(error) from None
        if usage is not None:
            tokens = getattr(getattr(response, "usage", None), "prompt_tokens", 0)
            if isinstance(tokens, int) and tokens > 0:
                usage.add(tokens, 0, 0)
            else:
                usage.add(tokens_from_letters(sum(len(text) for text in texts)), 0, 0)
        if (
            len(vectors) != len(texts)
            or len({len(vector) for vector in vectors}) != 1
            or any(not vector or not all(math.isfinite(x) for x in vector) or not any(vector) for vector in vectors)
        ):
            raise ChatProviderError(
                ChatFailureKind.INVALID_RESPONSE, "The provider did not give one usable vector for each text."
            )
        return vectors


class LangChainChatModelFactory:
    def __init__(self, max_output_tokens: int | None = None) -> None:
        self.max_output_tokens = max_output_tokens

    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> ConversationModel:
        model = LangChainChatModel(provider, max_output_tokens=self.max_output_tokens)
        return RetryingChatModel(model) if retry_passing_failures else model


class LangChainEmbeddingModelFactory:
    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> EmbeddingModel:
        model = LangChainEmbeddingModel(provider)
        return RetryingEmbeddingModel(model) if retry_passing_failures else model

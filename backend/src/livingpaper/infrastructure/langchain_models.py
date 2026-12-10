"""The chat and embedding models through LangChain (ChatOpenAI, OpenAIEmbeddings), which speak the OpenAI-compatible API: OpenAI,
OpenRouter, a local server such as Ollama or LM Studio.

The rules of every call to a provider hold (see provider_http.py): no redirect followed, a time limit, and errors that never carry
the body of an HTTP answer, the address or the key. LangChain's own retries are off: the application decides when to try again."""

import math
from typing import Any

import httpx2
import openai
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from pydantic import SecretStr

from livingpaper.application.chat_models import (
    ChatFailureKind,
    ChatMessage,
    ChatModel,
    ChatProviderError,
    EmbeddingModel,
    UsageMeter,
)
from livingpaper.domain.providers import LlmProvider
from livingpaper.infrastructure.provider_http import address_of
from livingpaper.infrastructure.retrying_chat_model import RetryingChatModel, RetryingEmbeddingModel

# A key the OpenAI client can send when the provider needs none (a local server): it refuses an empty one.
NO_KEY = "no-key"
DEFAULT_TIMEOUT = 300.0


def _base_url(provider: LlmProvider) -> str:
    address = address_of(provider.base_url, "")
    if address is None:
        # The text is not repeated: it may carry a password.
        raise ValueError("The base URL of the model must be an absolute http or https URL.")
    return address.rstrip("/")


def _http_client(timeout: float) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(follow_redirects=False, timeout=httpx2.Timeout(timeout, connect=15.0))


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
    def __init__(self, provider: LlmProvider, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.model = ChatOpenAI(
            model=provider.model,
            base_url=_base_url(provider),
            api_key=provider.api_key or NO_KEY,
            max_retries=0,
            timeout=timeout,
            http_async_client=_http_client(timeout),
            stream_usage=True,
        )

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        try:
            reply: Any = await self.model.ainvoke([_to_langchain(message) for message in messages])
        except (openai.OpenAIError, ValueError) as error:
            raise provider_error(error) from None
        if usage is not None:
            _count(reply, usage)
        text = reply.content if isinstance(reply.content, str) else ""
        if not text.strip():
            raise ChatProviderError(ChatFailureKind.EMPTY_REPLY, "The reply of the model was empty.")
        return text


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
            usage.add(tokens if isinstance(tokens, int) and tokens > 0 else 0, 0, 0)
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
    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> ChatModel:
        model = LangChainChatModel(provider)
        return RetryingChatModel(model) if retry_passing_failures else model


class LangChainEmbeddingModelFactory:
    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> EmbeddingModel:
        model = LangChainEmbeddingModel(provider)
        return RetryingEmbeddingModel(model) if retry_passing_failures else model

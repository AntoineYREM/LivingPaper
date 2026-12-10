import asyncio

import pytest

from livingpaper.application.chat_models import ChatFailureKind, ChatMessage, ChatProviderError, UsageMeter
from livingpaper.application.connection_tester import LlmConnectionTester
from livingpaper.application.connections import ConnectionFailure, ConnectionTestResult
from livingpaper.application.prompts import PromptFileError
from livingpaper.domain.providers import LlmProvider

PROVIDER = LlmProvider("m", "Test", "https://llm.example/v1", "sk", "gpt-test")


class Prompts:
    def __init__(self, error: PromptFileError | None = None) -> None:
        self.error = error

    def render(self, key: str, variables: object) -> str:
        if self.error:
            raise self.error
        assert key == "llm.connectionTest"
        return "Reply with the single word: pong"

    def chat_fingerprint(self) -> str:
        return ""


class Model:
    def __init__(self, error: Exception | None = None, delay: float = 0) -> None:
        self.error = error
        self.delay = delay
        self.retries: list[bool] = []
        self.sent: list[list[ChatMessage]] = []

    def create(self, provider: LlmProvider, retry_passing_failures: bool = True) -> "Model":
        self.retries.append(retry_passing_failures)
        return self

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        self.sent.append(messages)
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return "pong"

    async def embed(self, texts: list[str], usage: UsageMeter | None = None) -> list[list[float]]:
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return [[0.1]]


def make_tester(model: Model, prompts: Prompts | None = None, timeout: float = 5) -> LlmConnectionTester:
    return LlmConnectionTester(model, model, prompts or Prompts(), timeout)


def test_a_model_that_answers_works_and_is_tried_once_with_the_prompt_of_the_file() -> None:
    model = Model()

    assert asyncio.run(make_tester(model).test_chat(PROVIDER)) == ConnectionTestResult.ok()
    assert asyncio.run(make_tester(model).test_embedding(PROVIDER)) == ConnectionTestResult.ok()
    assert model.retries == [False, False]
    assert model.sent[0] == [ChatMessage("user", "Reply with the single word: pong")]


@pytest.mark.parametrize(
    ("error", "failure", "status"),
    [
        (ChatProviderError(ChatFailureKind.UNREACHABLE, "x"), ConnectionFailure.UNREACHABLE, None),
        (ChatProviderError(ChatFailureKind.TIMED_OUT, "x"), ConnectionFailure.UNREACHABLE, None),
        (ChatProviderError(ChatFailureKind.HTTP, "x", 401), ConnectionFailure.KEY_REFUSED, 401),
        (ChatProviderError(ChatFailureKind.HTTP, "x", 400), ConnectionFailure.MODEL_UNKNOWN, 400),
        (ChatProviderError(ChatFailureKind.HTTP, "x", 404), ConnectionFailure.MODEL_UNKNOWN, 404),
        (ChatProviderError(ChatFailureKind.HTTP, "x", 502), ConnectionFailure.PROVIDER_ERROR, 502),
        (ChatProviderError(ChatFailureKind.EMPTY_REPLY, "x"), ConnectionFailure.INVALID_RESPONSE, None),
        (ValueError("bad address"), ConnectionFailure.UNREACHABLE, None),
    ],
)
def test_a_failure_is_told_in_terms_the_user_can_fix(error: Exception, failure: ConnectionFailure, status: int | None) -> None:
    result = asyncio.run(make_tester(Model(error)).test_chat(PROVIDER))

    assert (result.success, result.failure, result.http_status) == (False, failure, status)


def test_a_model_too_slow_is_unreachable_and_a_broken_prompts_file_is_said() -> None:
    assert asyncio.run(make_tester(Model(delay=1), timeout=0.05).test_chat(PROVIDER)).failure == ConnectionFailure.UNREACHABLE

    broken = asyncio.run(
        make_tester(Model(), Prompts(PromptFileError("prompts.json", "llm.connectionTest", "the prompt is empty"))).test_chat(
            PROVIDER
        )
    )
    assert broken.failure == ConnectionFailure.PROMPT_FILE and broken.detail is not None and "llm.connectionTest" in broken.detail

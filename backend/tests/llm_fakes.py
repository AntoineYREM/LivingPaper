"""Fake providers: a list of models and a connection test that answer what a test asks. No test ever reaches a real provider."""

from livingpaper.application.connections import CatalogModel, ConnectionTestResult, ModelListResult
from livingpaper.domain.providers import LlmProvider, ModelKind


class FakeCatalog:
    def __init__(self, result: ModelListResult) -> None:
        self.result = result
        self.calls: list[tuple[str, str]] = []

    async def list_models(self, base_url: str, api_key: str) -> ModelListResult:
        self.calls.append((base_url, api_key))
        return self.result


class FakeTester:
    def __init__(self, chat: ConnectionTestResult | None = None, embedding: ConnectionTestResult | None = None) -> None:
        self.chat = chat or ConnectionTestResult.ok()
        self.embedding = embedding or ConnectionTestResult.ok()
        self.calls: list[str] = []

    async def test_chat(self, provider: LlmProvider) -> ConnectionTestResult:
        self.calls.append(f"chat {provider.model}")
        return self.chat

    async def test_embedding(self, provider: LlmProvider) -> ConnectionTestResult:
        self.calls.append(f"embedding {provider.model}")
        return self.embedding


LIST = ModelListResult(
    [
        CatalogModel("openai/gpt-5-mini", "GPT-5 mini", ModelKind.CHAT, 400_000),
        CatalogModel("tiny", context=2_048),
        CatalogModel("bge-m3", kind=ModelKind.EMBEDDING, context=8_192),
        CatalogModel("mystery"),
    ]
)

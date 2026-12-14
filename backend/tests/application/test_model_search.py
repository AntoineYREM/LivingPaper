from decimal import Decimal

from livingpaper.application.connections import CatalogModel
from livingpaper.application.model_search import ModelFilter, find_models, is_free
from livingpaper.domain.providers import ModelKind

MODELS = [
    CatalogModel("openai/gpt-5", "GPT-5", ModelKind.CHAT, 400_000, Decimal("1.25"), Decimal(10)),
    CatalogModel("meta/llama-free", "Llama free", ModelKind.CHAT, 128_000, Decimal(0), Decimal(0)),
    CatalogModel("tiny-chat", kind=ModelKind.CHAT, context=2_048),
    CatalogModel("baai/bge-m3", kind=ModelKind.EMBEDDING, context=8_192),
    CatalogModel("mystery"),
]


def ids(kind: ModelFilter = ModelFilter.ALL, query: str = "", free: bool = False, kept: set[str] | None = None) -> list[str]:
    return [model.id for model in find_models(MODELS, kept or set(), query, kind, free).models]


def test_every_word_must_be_in_the_name_or_the_id_whatever_the_case() -> None:
    assert ids(query="openai  gpt") == ["openai/gpt-5"]
    assert ids(query="LLAMA free") == ["meta/llama-free"]
    assert ids(query="nothing") == []


def test_a_filter_keeps_the_models_of_unknown_kind_and_free_means_both_prices_nil() -> None:
    assert ids(ModelFilter.EMBEDDING) == ["baai/bge-m3", "mystery"]
    assert ids(ModelFilter.CHAT) == ["openai/gpt-5", "meta/llama-free", "mystery"]
    assert ids(free=True) == ["meta/llama-free"] and not is_free(MODELS[4])


def test_a_model_too_small_is_hidden_and_counted_unless_it_was_kept_and_kept_ones_come_first() -> None:
    assert find_models(MODELS, set(), "", ModelFilter.ALL, False).hidden == 1
    assert ids(kept={"tiny-chat", "mystery"}) == ["tiny-chat", "mystery", "openai/gpt-5", "meta/llama-free", "baai/bge-m3"]

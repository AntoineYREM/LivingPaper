"""Searching the list of a provider: every word of the query in the name or the id, the kind asked for, the free ones only. A model
too small to be used is left out and counted; one the user kept is always shown, first."""

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum

from livingpaper.application.connections import CatalogModel
from livingpaper.domain.providers import ModelKind, ModelUse, fits, is_usable


class ModelFilter(StrEnum):
    ALL = "all"
    CHAT = "chat"
    EMBEDDING = "embedding"


@dataclass(frozen=True)
class ModelSearchResult:
    models: list[CatalogModel]
    # The models that match but whose context is too small to be used.
    hidden: int


def is_free(model: CatalogModel) -> bool:
    return model.input_price == 0 and (model.output_price or 0) == 0


def find_models(
    models: list[CatalogModel], kept: Collection[str], query: str | None, kind: ModelFilter, free_only: bool
) -> ModelSearchResult:
    words = [word.casefold() for word in (query or "").split(" ") if word.strip()]
    asked = [
        model
        for model in models
        if _of_the_kind(model, kind)
        and (not free_only or is_free(model))
        and all(word.strip() in f"{model.label or ''} {model.id}".casefold() for word in words)
    ]
    shown = [model for model in asked if model.id in kept or _usable(model, kind)]
    # Stable: the order of the provider stays, the kept ones come first.
    shown.sort(key=lambda model: model.id not in kept)
    return ModelSearchResult(shown, len(asked) - len(shown))


def _of_the_kind(model: CatalogModel, kind: ModelFilter) -> bool:
    if kind == ModelFilter.CHAT:
        return model.kind != ModelKind.EMBEDDING
    if kind == ModelFilter.EMBEDDING:
        return model.kind != ModelKind.CHAT
    return True


def _usable(model: CatalogModel, kind: ModelFilter) -> bool:
    if kind == ModelFilter.CHAT:
        return fits(model.kind, model.context, ModelUse.CHAT)
    if kind == ModelFilter.EMBEDDING:
        return fits(model.kind, model.context, ModelUse.EMBEDDING)
    return is_usable(model.kind, model.context)

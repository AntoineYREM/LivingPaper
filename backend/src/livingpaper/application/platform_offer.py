"""The use cases of the public offer: which books visitors see, the 3 featured characters, and the chat models of the public
and of classes. A character is featured only when its book is offered to the public; withdrawing the book unfeatures it."""

from dataclasses import replace
from typing import Protocol

from livingpaper.application.library import Library
from livingpaper.application.settings import SettingsFileError
from livingpaper.application.settings_service import SettingsService
from livingpaper.domain.book import BookId, BookStatus
from livingpaper.domain.costs import priced
from livingpaper.domain.offer import FEATURED_COUNT, STARTERS, FeaturedCharacter, PlatformOffer
from livingpaper.domain.providers import KeptModel, LlmProvider, ModelUse, model_fits


class OfferStore(Protocol):
    def load(self) -> PlatformOffer: ...

    def save(self, offer: PlatformOffer) -> None: ...


class OfferBooks(Protocol):
    def exists_done(self, book_id: str) -> bool: ...

    def has_character(self, book_id: str, position: int) -> bool: ...

    def positions(self, book_id: str) -> tuple[int, ...]: ...


class MemoryOfferStore:
    def __init__(self) -> None:
        self._offer = PlatformOffer()

    def load(self) -> PlatformOffer:
        return self._offer

    def save(self, offer: PlatformOffer) -> None:
        self._offer = offer


class OfferService:
    def __init__(
        self,
        store: OfferStore,
        books: OfferBooks,
        settings: SettingsService | None = None,
    ) -> None:
        self.store = store
        self.books = books
        self.settings = settings

    def current(self) -> PlatformOffer:
        return self._cleaned(self.store.load())

    def featured(self) -> tuple[FeaturedCharacter, ...]:
        return self.current().featured

    def home_characters(self) -> tuple[FeaturedCharacter, ...]:
        """The characters of the home page: those the admin chose, then, for the places left, the first character of each offered
        book, then the second, and so on. The home page is never without a choice while a book is offered."""
        offer = self.current()
        chosen = list(offer.featured)
        taken = {item.book_id for item in chosen}
        # A book with no character chosen comes first.
        books = sorted(offer.public_book_ids, key=lambda book_id: book_id in taken)
        positions = {book_id: self.books.positions(book_id) for book_id in books}
        for rank in range(FEATURED_COUNT):
            for book_id in books:
                if rank < len(positions[book_id]):
                    item = FeaturedCharacter(book_id, positions[book_id][rank])
                    if item not in chosen:
                        chosen.append(item)
        return tuple(chosen[:FEATURED_COUNT])

    def starters_offered(self) -> bool:
        return self.current().featured == STARTERS

    def starters_possible(self) -> bool:
        return all(self.books.has_character(item.book_id, item.position) for item in STARTERS)

    def offer_starters(self) -> bool:
        """The books shipped with the application, for the public and for classes, and their three characters at the front."""
        if not self.starters_possible():
            return False
        for item in STARTERS:
            self.offer(item.book_id, public=True, classes=True)
        return self.set_featured(list(STARTERS))

    def is_offered_to_public(self, book_id: str) -> bool:
        return book_id in self.current().public_book_ids

    def is_offered_to_classes(self, book_id: str) -> bool:
        return book_id in self.current().class_book_ids

    def offer(self, book_id: str, public: bool, classes: bool) -> bool:
        if not self.books.exists_done(book_id):
            return False
        offer = self.current()
        public_ids = _with(offer.public_book_ids, book_id, public)
        class_ids = _with(offer.class_book_ids, book_id, classes)
        featured = tuple(item for item in offer.featured if item.book_id in public_ids)
        self.store.save(replace(offer, public_book_ids=public_ids, class_book_ids=class_ids, featured=featured))
        return True

    def set_featured(self, featured: list[FeaturedCharacter]) -> bool:
        if len(featured) != FEATURED_COUNT:
            return False
        offer = self.current()
        seen: set[tuple[str, int]] = set()
        for item in featured:
            key = (item.book_id, item.position)
            if key in seen:
                return False
            seen.add(key)
            if item.book_id not in offer.public_book_ids:
                return False
            if not self.books.has_character(item.book_id, item.position):
                return False
        self.store.save(replace(offer, featured=tuple(featured)))
        return True

    def choose_public_model(self, model_id: str | None) -> bool:
        return self._choose("public_model_id", model_id)

    def choose_class_model(self, model_id: str | None) -> bool:
        return self._choose("class_model_id", model_id)

    def public_chat_provider(self) -> LlmProvider | None:
        return self._provider(self.current().public_model_id)

    def class_chat_provider(self) -> LlmProvider | None:
        return self._provider(self.current().class_model_id)

    def class_chat_ready(self) -> bool:
        """True when a class model is chosen and has a price. A missing price cannot be the model for classes."""
        model_id = self.current().class_model_id
        return model_id is not None and self._model_ok(model_id)

    def public_chat_available(self) -> bool:
        return self.public_chat_provider() is not None

    def forget_missing_models(self) -> None:
        offer = self.current()
        public_id = offer.public_model_id if self._model_ok(offer.public_model_id) else None
        class_id = offer.class_model_id if self._model_ok(offer.class_model_id) else None
        if public_id != offer.public_model_id or class_id != offer.class_model_id:
            self.store.save(replace(offer, public_model_id=public_id, class_model_id=class_id))

    def _choose(self, field_name: str, model_id: str | None) -> bool:
        if model_id is not None and not self._model_ok(model_id):
            return False
        offer = self.current()
        if field_name == "public_model_id":
            self.store.save(replace(offer, public_model_id=model_id))
        else:
            self.store.save(replace(offer, class_model_id=model_id))
        return True

    def _model_ok(self, model_id: str | None) -> bool:
        if model_id is None:
            return True
        if self.settings is None:
            return True
        try:
            view = self.settings.get()
        except SettingsFileError:
            return False
        chosen = next((model for model in view.models if model.id == model_id), None)
        if chosen is None or chosen.key_unreadable:
            return False
        kept = KeptModel(
            chosen.id,
            chosen.account_id,
            chosen.model,
            chosen.label,
            chosen.kind,
            chosen.context,
            chosen.input_price,
            chosen.output_price,
        )
        return model_fits(kept, ModelUse.CHAT) and priced(kept.input_price, kept.output_price)

    def _provider(self, model_id: str | None) -> LlmProvider | None:
        if model_id is None or self.settings is None:
            return None
        try:
            settings = self.settings.repository.load()
        except SettingsFileError:
            return None
        if not self._model_ok(model_id):
            return None
        return next((provider for provider in settings.providers if provider.id == model_id), None)

    def _cleaned(self, offer: PlatformOffer) -> PlatformOffer:
        public_ids = tuple(book_id for book_id in offer.public_book_ids if self.books.exists_done(book_id))
        class_ids = tuple(book_id for book_id in offer.class_book_ids if self.books.exists_done(book_id))
        featured = tuple(
            item
            for item in offer.featured
            if item.book_id in public_ids and self.books.has_character(item.book_id, item.position)
        )
        cleaned = replace(offer, public_book_ids=public_ids, class_book_ids=class_ids, featured=featured)
        if cleaned != offer:
            self.store.save(cleaned)
        return cleaned


class LibraryOfferBooks:
    def __init__(self, library: Library) -> None:
        self.library = library

    def exists_done(self, book_id: str) -> bool:
        parsed = BookId.try_parse(book_id)
        found = None if parsed is None else self.library.find(parsed)
        return found is not None and found.book.status == BookStatus.DONE

    def has_character(self, book_id: str, position: int) -> bool:
        return position in self.positions(book_id)

    def positions(self, book_id: str) -> tuple[int, ...]:
        parsed = BookId.try_parse(book_id)
        found = None if parsed is None else self.library.find(parsed)
        if found is None or found.book.status != BookStatus.DONE:
            return ()
        return tuple(sorted(character.position for character in found.book.characters))


def _with(ids: tuple[str, ...], book_id: str, present: bool) -> tuple[str, ...]:
    without = tuple(item for item in ids if item != book_id)
    return (*without, book_id) if present else without

"""The books offered to the public and to classes, the 3 featured characters, and the chat models of platform mode."""

from livingpaper.application.platform_offer import MemoryOfferStore, OfferService
from livingpaper.domain.book import BookId
from livingpaper.domain.offer import FEATURED_COUNT, FeaturedCharacter


class Books:
    def __init__(self, *ids: str) -> None:
        self.ids = set(ids)
        self.characters = {book_id: {1, 2, 3} for book_id in ids}

    def exists_done(self, book_id: str) -> bool:
        return book_id in self.ids

    def has_character(self, book_id: str, position: int) -> bool:
        return position in self.characters.get(book_id, set())


def service(*ids: str) -> OfferService:
    return OfferService(MemoryOfferStore(), Books(*ids))


def test_a_character_of_a_book_not_offered_to_the_public_cannot_be_featured() -> None:
    offer = service("alice", "cyrano")
    offer.offer("alice", public=True, classes=False)

    refused = offer.set_featured(
        [
            FeaturedCharacter("alice", 1),
            FeaturedCharacter("cyrano", 1),
            FeaturedCharacter("alice", 2),
        ]
    )

    assert refused is False
    assert offer.featured() == ()


def test_a_book_withdrawn_from_the_public_offer_is_no_longer_featured() -> None:
    offer = service("alice", "cyrano", "bovary")
    for book_id in ("alice", "cyrano", "bovary"):
        offer.offer(book_id, public=True, classes=False)
    assert offer.set_featured([FeaturedCharacter("alice", 1), FeaturedCharacter("cyrano", 1), FeaturedCharacter("bovary", 1)])

    offer.offer("cyrano", public=False, classes=False)

    featured = offer.featured()
    assert FeaturedCharacter("cyrano", 1) not in featured
    assert FeaturedCharacter("alice", 1) in featured
    assert offer.is_offered_to_public("cyrano") is False


def test_featuring_needs_three_characters_of_offered_books() -> None:
    offer = service("alice")
    offer.offer("alice", public=True, classes=False)

    assert offer.set_featured([FeaturedCharacter("alice", 1)]) is False
    assert FEATURED_COUNT == 3
    assert offer.set_featured([FeaturedCharacter("alice", 1), FeaturedCharacter("alice", 2), FeaturedCharacter("alice", 3)])
    assert len(offer.featured()) == 3


def test_a_missing_character_cannot_be_featured() -> None:
    offer = service("alice")
    offer.offer("alice", public=True, classes=False)

    assert (
        offer.set_featured([FeaturedCharacter("alice", 1), FeaturedCharacter("alice", 2), FeaturedCharacter("alice", 9)]) is False
    )


def test_only_a_finished_book_can_be_offered() -> None:
    offer = service("alice")

    assert offer.offer("missing", public=True, classes=False) is False
    assert offer.is_offered_to_public("missing") is False
    assert BookId.try_parse("alice") is not None

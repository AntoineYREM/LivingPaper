"""What platform mode offers: books for the public and for classes, and the featured characters of the home page."""

from dataclasses import dataclass, field

FEATURED_COUNT = 3


@dataclass(frozen=True)
class FeaturedCharacter:
    book_id: str
    position: int


# The three books shipped with the application, each with its best known character: what the home page offers by default.
STARTERS = (
    FeaturedCharacter("madame-bovary", 1),
    FeaturedCharacter("cyrano-de-bergerac", 1),
    FeaturedCharacter("alice-s-adventures-in-wonderland", 1),
)


@dataclass(frozen=True)
class PlatformOffer:
    public_model_id: str | None = None
    class_model_id: str | None = None
    public_book_ids: tuple[str, ...] = ()
    class_book_ids: tuple[str, ...] = ()
    featured: tuple[FeaturedCharacter, ...] = field(default_factory=tuple)

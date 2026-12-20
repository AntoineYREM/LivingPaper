"""What platform mode offers: books for the public and for classes, and the featured characters of the home page."""

from dataclasses import dataclass, field

FEATURED_COUNT = 3


@dataclass(frozen=True)
class FeaturedCharacter:
    book_id: str
    position: int


@dataclass(frozen=True)
class PlatformOffer:
    public_model_id: str | None = None
    class_model_id: str | None = None
    public_book_ids: tuple[str, ...] = ()
    class_book_ids: tuple[str, ...] = ()
    featured: tuple[FeaturedCharacter, ...] = field(default_factory=tuple)

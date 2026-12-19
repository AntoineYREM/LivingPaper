"""The platform offer (models, books, featured characters) in the database."""

from pathlib import Path

from livingpaper.domain.offer import FeaturedCharacter, PlatformOffer
from livingpaper.persistence.database import database_url, migrate, open_engine, open_sessions
from livingpaper.persistence.sql_offer_store import SqlOfferStore


def test_an_empty_database_has_no_offer(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        store = SqlOfferStore(open_sessions(engine))
        offer = store.load()
    finally:
        engine.dispose()

    assert offer == PlatformOffer()


def test_the_offer_is_saved_and_read_back(tmp_path: Path) -> None:
    engine = open_engine(database_url(None, tmp_path))
    try:
        migrate(engine)
        store = SqlOfferStore(open_sessions(engine))
        saved = PlatformOffer(
            public_model_id="a" * 32,
            class_model_id="b" * 32,
            public_book_ids=("alice", "cyrano"),
            class_book_ids=("alice",),
            featured=(
                FeaturedCharacter("alice", 1),
                FeaturedCharacter("cyrano", 2),
                FeaturedCharacter("alice", 3),
            ),
        )
        store.save(saved)
        loaded = store.load()
    finally:
        engine.dispose()

    assert loaded == saved

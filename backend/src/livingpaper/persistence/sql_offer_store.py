"""The public offer of platform mode, in the database."""

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from livingpaper.domain.offer import FeaturedCharacter, PlatformOffer

PUBLIC_MODEL = "public_model"
CLASS_MODEL = "class_model"
PUBLIC = "public"
CLASSES = "classes"


class SqlOfferStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def load(self) -> PlatformOffer:
        with self._sessions() as session:
            choices = {row[0]: row[1] for row in session.execute(text("SELECT name, value FROM platform_choice"))}
            offered = list(session.execute(text("SELECT book_id, audience FROM offered_book")))
            featured_rows = list(session.execute(text("SELECT slot, book_id, position FROM featured_character ORDER BY slot")))
        public_books = tuple(row[0] for row in offered if row[1] == PUBLIC)
        class_books = tuple(row[0] for row in offered if row[1] == CLASSES)
        featured = tuple(FeaturedCharacter(row[1], int(row[2])) for row in featured_rows)
        return PlatformOffer(
            public_model_id=choices.get(PUBLIC_MODEL) or None,
            class_model_id=choices.get(CLASS_MODEL) or None,
            public_book_ids=public_books,
            class_book_ids=class_books,
            featured=featured,
        )

    def save(self, offer: PlatformOffer) -> None:
        with self._sessions() as session:
            session.execute(text("DELETE FROM platform_choice"))
            session.execute(text("DELETE FROM offered_book"))
            session.execute(text("DELETE FROM featured_character"))
            session.execute(
                text("INSERT INTO platform_choice (name, value) VALUES (:name, :value)"),
                {"name": PUBLIC_MODEL, "value": offer.public_model_id},
            )
            session.execute(
                text("INSERT INTO platform_choice (name, value) VALUES (:name, :value)"),
                {"name": CLASS_MODEL, "value": offer.class_model_id},
            )
            for book_id in offer.public_book_ids:
                session.execute(
                    text("INSERT INTO offered_book (book_id, audience) VALUES (:book_id, :audience)"),
                    {"book_id": book_id, "audience": PUBLIC},
                )
            for book_id in offer.class_book_ids:
                session.execute(
                    text("INSERT INTO offered_book (book_id, audience) VALUES (:book_id, :audience)"),
                    {"book_id": book_id, "audience": CLASSES},
                )
            for slot, item in enumerate(offer.featured, start=1):
                session.execute(
                    text("INSERT INTO featured_character (slot, book_id, position) VALUES (:slot, :book_id, :position)"),
                    {"slot": slot, "book_id": item.book_id, "position": item.position},
                )
            session.commit()

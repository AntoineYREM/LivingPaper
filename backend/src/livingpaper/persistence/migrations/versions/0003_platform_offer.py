"""The public offer of platform mode: chat models, books offered, featured characters.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "platform_choice",
        sa.Column("name", sa.Unicode(32), primary_key=True),
        sa.Column("value", sa.Unicode(80), nullable=True),
    )
    op.create_table(
        "offered_book",
        sa.Column("book_id", sa.Unicode(80), primary_key=True),
        sa.Column("audience", sa.Unicode(16), primary_key=True),
    )
    op.create_table(
        "featured_character",
        sa.Column("slot", sa.Integer(), primary_key=True),
        sa.Column("book_id", sa.Unicode(80), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint("slot >= 1 AND slot <= 3", name="ck_featured_character_slot"),
    )


def downgrade() -> None:
    op.drop_table("featured_character")
    op.drop_table("offered_book")
    op.drop_table("platform_choice")

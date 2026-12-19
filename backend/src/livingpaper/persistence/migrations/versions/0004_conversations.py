"""Stored conversations of platform mode: the visitor, the book, the character, the dates, and the messages.

Costs of PAPER-147 do not live on these rows: deleting a conversation deletes its messages only.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "conversation",
        sa.Column("id", sa.Unicode(32), primary_key=True),
        sa.Column("visitor_id", sa.Unicode(64), nullable=False),
        sa.Column("book_id", sa.Unicode(80), nullable=False),
        sa.Column("character_position", sa.Integer(), nullable=False),
        sa.Column("character_name", sa.Unicode(100), nullable=False),
        sa.Column("book_title", sa.Unicode(300), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_conversation_updated_at", "conversation", ["updated_at"])
    op.create_index("ix_conversation_visitor_id", "conversation", ["visitor_id"])
    op.create_table(
        "conversation_message",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("conversation_id", sa.Unicode(32), sa.ForeignKey("conversation.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("role", sa.Unicode(16), nullable=False),
        sa.Column("content", sa.UnicodeText(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("conversation_id", "position", name="uq_conversation_message_position"),
    )


def downgrade() -> None:
    op.drop_table("conversation_message")
    op.drop_index("ix_conversation_visitor_id", table_name="conversation")
    op.drop_index("ix_conversation_updated_at", table_name="conversation")
    op.drop_table("conversation")

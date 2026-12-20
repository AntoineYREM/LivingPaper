"""Summaries of student conversations, kept with the conversation.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    with op.batch_alter_table("conversation") as batch:
        batch.add_column(sa.Column("summary", sa.UnicodeText(), nullable=True))
        batch.add_column(sa.Column("summary_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("summary_message_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("conversation") as batch:
        batch.drop_column("summary_message_count")
        batch.drop_column("summary_at")
        batch.drop_column("summary")

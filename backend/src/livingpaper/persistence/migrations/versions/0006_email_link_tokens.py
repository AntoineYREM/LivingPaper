"""Single-use e-mail link tokens: only a hash is stored.

Revision ID: 0006
Revises: 0002
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "email_link_token",
        sa.Column("token_hash", sa.Unicode(64), primary_key=True),
        sa.Column("purpose", sa.Unicode(32), nullable=False),
        sa.Column("person", sa.Unicode(254), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_email_link_token_person", "email_link_token", ["purpose", "person"])


def downgrade() -> None:
    op.drop_index("ix_email_link_token_person", table_name="email_link_token")
    op.drop_table("email_link_token")

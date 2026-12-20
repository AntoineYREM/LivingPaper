"""Cost lines, budget limits, the rate limit of the public chat, and IP hashes.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "budget_setting",
        sa.Column("name", sa.Unicode(32), primary_key=True),
        sa.Column("value", sa.Unicode(32), nullable=False),
    )
    op.create_table(
        "cost_line",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("day", sa.Unicode(10), nullable=False),
        sa.Column("visitor_id", sa.Unicode(64), nullable=False),
        sa.Column("ip_hash", sa.Unicode(64), nullable=False),
        sa.Column("kind", sa.Unicode(16), nullable=False),
        sa.Column("model_id", sa.Unicode(80), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("cached_input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost", sa.Unicode(32), nullable=False),
    )
    op.create_table(
        "rate_hit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("ip_hash", sa.Unicode(64), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "ip_seen",
        sa.Column("ip_hash", sa.Unicode(64), primary_key=True),
        sa.Column("last_seen", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "visitor_seen",
        sa.Column("visitor_id", sa.Unicode(64), primary_key=True),
        sa.Column("first_seen", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("visitor_seen")
    op.drop_table("ip_seen")
    op.drop_table("rate_hit")
    op.drop_table("cost_line")
    op.drop_table("budget_setting")

"""Schema info: which application owns the database.

The first table proves that the migrations run, on SQLite and SQL Server; the accounts come with the next migration (PAPER-144).

Revision ID: 0001
Revises:
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    schema_info = op.create_table(
        "schema_info",
        sa.Column("name", sa.Unicode(100), primary_key=True),
        sa.Column("value", sa.Unicode(400), nullable=False),
    )
    op.bulk_insert(schema_info, [{"name": "application", "value": "LivingPaper"}])


def downgrade() -> None:
    op.drop_table("schema_info")

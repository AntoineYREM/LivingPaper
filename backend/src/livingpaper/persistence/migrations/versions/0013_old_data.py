"""The date of a lock, so an old one can be deleted, and the indexes of the budgets.

The locks already there are deleted: they had no date, and those of the admin held the IP address in clear.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    for table in ("sign_in_lock", "student_lock"):
        op.execute(sa.delete(sa.table(table)))
        op.add_column(table, sa.Column("updated_at", sa.DateTime(), nullable=True))
    op.create_index("ix_cost_line_day", "cost_line", ["day"])
    op.create_index("ix_cost_line_at", "cost_line", ["at"])
    op.create_index("ix_rate_hit_ip_hash", "rate_hit", ["ip_hash"])


def downgrade() -> None:
    op.drop_index("ix_rate_hit_ip_hash", table_name="rate_hit")
    op.drop_index("ix_cost_line_at", table_name="cost_line")
    op.drop_index("ix_cost_line_day", table_name="cost_line")
    for table in ("student_lock", "sign_in_lock"):
        op.drop_column(table, "updated_at")

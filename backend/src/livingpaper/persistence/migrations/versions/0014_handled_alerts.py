"""When the admin and the teacher each marked an alert as handled.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("kill_switch_alert", sa.Column("admin_handled_at", sa.DateTime(), nullable=True))
    op.add_column("kill_switch_alert", sa.Column("teacher_handled_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("kill_switch_alert", "teacher_handled_at")
    op.drop_column("kill_switch_alert", "admin_handled_at")

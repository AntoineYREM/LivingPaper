"""Classes of teachers, their books, and a class id on cost lines.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "classroom",
        sa.Column("id", sa.Unicode(32), primary_key=True),
        sa.Column("teacher_id", sa.Unicode(32), sa.ForeignKey("teacher_account.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Unicode(100), nullable=False),
        sa.Column("code", sa.Unicode(6), nullable=False),
        sa.Column("closed", sa.Boolean(), nullable=False),
        sa.Column("budget", sa.Unicode(32), nullable=False),
        sa.Column("informed_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("code", name="uq_classroom_code"),
    )
    op.create_index("ix_classroom_teacher_id", "classroom", ["teacher_id"])
    op.create_table(
        "classroom_book",
        sa.Column("classroom_id", sa.Unicode(32), sa.ForeignKey("classroom.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("book_id", sa.Unicode(80), primary_key=True),
    )
    op.add_column("cost_line", sa.Column("class_id", sa.Unicode(32), nullable=True))


def downgrade() -> None:
    op.drop_column("cost_line", "class_id")
    op.drop_table("classroom_book")
    op.drop_index("ix_classroom_teacher_id", table_name="classroom")
    op.drop_table("classroom")

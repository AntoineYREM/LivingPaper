"""Teacher requests, teacher accounts and teacher sessions.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "teacher_request",
        sa.Column("id", sa.Unicode(32), primary_key=True),
        sa.Column("name", sa.Unicode(100), nullable=False),
        sa.Column("email", sa.Unicode(254), nullable=False),
        sa.Column("school", sa.Unicode(200), nullable=False),
        sa.Column("language", sa.Unicode(8), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("email", name="uq_teacher_request_email"),
    )
    op.create_table(
        "teacher_account",
        sa.Column("id", sa.Unicode(32), primary_key=True),
        sa.Column("name", sa.Unicode(100), nullable=False),
        sa.Column("email", sa.Unicode(254), nullable=False),
        sa.Column("school", sa.Unicode(200), nullable=False),
        sa.Column("password_hash", sa.Unicode(255), nullable=False),
        sa.Column("language", sa.Unicode(8), nullable=False),
        sa.Column("disabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("email", name="uq_teacher_account_email"),
    )
    op.create_table(
        "teacher_session",
        sa.Column("id_hash", sa.Unicode(64), primary_key=True),
        sa.Column("teacher_id", sa.Unicode(32), sa.ForeignKey("teacher_account.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_teacher_session_teacher_id", "teacher_session", ["teacher_id"])


def downgrade() -> None:
    op.drop_index("ix_teacher_session_teacher_id", table_name="teacher_session")
    op.drop_table("teacher_session")
    op.drop_table("teacher_account")
    op.drop_table("teacher_request")

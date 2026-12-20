"""Students of a class, their sessions, entry locks, and the student of a conversation.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "student",
        sa.Column("id", sa.Unicode(32), primary_key=True),
        sa.Column("class_id", sa.Unicode(32), sa.ForeignKey("classroom.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.Unicode(80), nullable=False),
        sa.Column("name_key", sa.Unicode(80), nullable=False),
        sa.Column("code", sa.Unicode(4), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_message_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("class_id", "name_key", name="uq_student_class_name"),
    )
    op.create_index("ix_student_class_id", "student", ["class_id"])
    op.create_table(
        "student_session",
        sa.Column("id_hash", sa.Unicode(64), primary_key=True),
        sa.Column("student_id", sa.Unicode(32), sa.ForeignKey("student.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_student_session_student_id", "student_session", ["student_id"])
    op.create_table(
        "student_lock",
        sa.Column("kind", sa.Unicode(16), primary_key=True),
        sa.Column("lock_key", sa.Unicode(120), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(), nullable=True),
    )
    with op.batch_alter_table("conversation") as batch:
        batch.add_column(sa.Column("student_id", sa.Unicode(32), nullable=True))
        batch.add_column(sa.Column("class_id", sa.Unicode(32), nullable=True))
    op.create_index("ix_conversation_student_id", "conversation", ["student_id"])
    with op.batch_alter_table("kill_switch_alert") as batch:
        batch.add_column(sa.Column("class_id", sa.Unicode(32), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("kill_switch_alert") as batch:
        batch.drop_column("class_id")
    op.drop_index("ix_conversation_student_id", table_name="conversation")
    with op.batch_alter_table("conversation") as batch:
        batch.drop_column("class_id")
        batch.drop_column("student_id")
    op.drop_table("student_lock")
    op.drop_index("ix_student_session_student_id", table_name="student_session")
    op.drop_table("student_session")
    op.drop_index("ix_student_class_id", table_name="student")
    op.drop_table("student")

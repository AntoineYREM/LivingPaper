"""Kill switch of platform mode: a blocked conversation, and the alerts the admin reads.

Revision ID: 0007
Revises: 0005
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    with op.batch_alter_table("conversation") as batch:
        batch.add_column(sa.Column("blocked", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "kill_switch_alert",
        sa.Column("id", sa.Unicode(32), primary_key=True),
        sa.Column(
            "conversation_id",
            sa.Unicode(32),
            sa.ForeignKey("conversation.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("message", sa.UnicodeText(), nullable=False),
        sa.Column("categories", sa.Unicode(300), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_kill_switch_alert_created_at", "kill_switch_alert", ["created_at"])
    op.create_index("ix_kill_switch_alert_conversation_id", "kill_switch_alert", ["conversation_id"])


def downgrade() -> None:
    op.drop_index("ix_kill_switch_alert_conversation_id", table_name="kill_switch_alert")
    op.drop_index("ix_kill_switch_alert_created_at", table_name="kill_switch_alert")
    op.drop_table("kill_switch_alert")
    with op.batch_alter_table("conversation") as batch:
        # SQL Server keeps the default of a column as a constraint, which must go first.
        batch.drop_column("blocked", mssql_drop_default=True)

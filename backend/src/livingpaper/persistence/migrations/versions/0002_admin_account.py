"""The admin account of platform mode, its recovery codes, its sessions, and the sign-in locks.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-19
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "admin_account",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.Unicode(254), nullable=False),
        sa.Column("password_hash", sa.Unicode(255), nullable=False),
        sa.Column("totp_secret", sa.Unicode(512), nullable=False),
        sa.Column("last_totp_step", sa.Integer(), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_admin_account_one"),
        sa.UniqueConstraint("email", name="uq_admin_account_email"),
    )
    op.create_table(
        "admin_recovery_code",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("code_hash", sa.Unicode(255), nullable=False),
        sa.Column("used", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "admin_session",
        sa.Column("id_hash", sa.Unicode(64), primary_key=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "sign_in_lock",
        sa.Column("kind", sa.Unicode(16), primary_key=True),
        sa.Column("lock_key", sa.Unicode(254), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("sign_in_lock")
    op.drop_table("admin_session")
    op.drop_table("admin_recovery_code")
    op.drop_table("admin_account")

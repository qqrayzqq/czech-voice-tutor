"""Add durable pilot usage reservations, global admission lock, and leases.

Revision ID: f53a1c9d8270
Revises: e82b0df514c9
"""

import sqlalchemy as sa
from alembic import op

revision = "f53a1c9d8270"
down_revision = "e82b0df514c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "usage_accounts",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_user_id"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column("trial_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "usage_operations",
        sa.Column("key", sa.Text(), primary_key=True),
        sa.Column(
            "user_id", sa.BigInteger(), sa.ForeignKey("usage_accounts.user_id"), nullable=False
        ),
        sa.Column("resource", sa.Text(), nullable=False),
        sa.Column("units", sa.Integer(), nullable=False),
        sa.Column("quota_period", sa.Text(), nullable=False),
        sa.Column("budget_day", sa.Date(), nullable=False),
        sa.Column("budget_month", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("reserve_micro", sa.BigInteger(), nullable=False),
        sa.Column("actual_micro", sa.BigInteger(), nullable=True),
        sa.Column("external_id", sa.Text(), nullable=True),
        sa.Column("quota_refunded", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("resource IN ('asr', 'llm', 'tts')", name="ck_usage_resource"),
        sa.CheckConstraint(
            "state IN ('reserved', 'submitted', 'settled', 'unknown', 'failed', 'cancelled')",
            name="ck_usage_state",
        ),
        sa.CheckConstraint("units > 0 AND reserve_micro >= 0", name="ck_usage_positive"),
        sa.CheckConstraint("actual_micro IS NULL OR actual_micro >= 0", name="ck_usage_actual"),
    )
    for name in ("user_id", "quota_period", "budget_day", "budget_month", "submitted_at"):
        op.create_index(f"ix_usage_operations_{name}", "usage_operations", [name])
    op.create_table(
        "usage_mutex",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("version", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.execute(sa.text("INSERT INTO usage_mutex (id, version) VALUES (1, 0)"))
    op.create_table(
        "usage_slots",
        sa.Column("token", sa.Text(), primary_key=True),
        sa.Column("request_key", sa.Text(), nullable=False, unique=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_usage_slots_expires_at", "usage_slots", ["expires_at"])
    op.create_table(
        "usage_warnings",
        sa.Column("period_key", sa.Text(), primary_key=True),
        sa.Column("threshold", sa.Integer(), primary_key=True, autoincrement=False),
        sa.CheckConstraint("threshold IN (70, 90)", name="ck_usage_warning_threshold"),
    )


def downgrade() -> None:
    op.drop_table("usage_warnings")
    op.drop_index("ix_usage_slots_expires_at", table_name="usage_slots")
    op.drop_table("usage_slots")
    op.drop_table("usage_mutex")
    for name in ("user_id", "quota_period", "budget_day", "budget_month", "submitted_at"):
        op.drop_index(f"ix_usage_operations_{name}", table_name="usage_operations")
    op.drop_table("usage_operations")
    op.drop_table("usage_accounts")

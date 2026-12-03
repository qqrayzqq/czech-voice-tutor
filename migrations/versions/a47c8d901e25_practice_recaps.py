"""Persist evidence-backed conversation recaps and their separate accounting purpose.

Revision ID: a47c8d901e25
Revises: e3a8b7c4d612
"""

import sqlalchemy as sa
from alembic import op

revision = "a47c8d901e25"
down_revision = "e3a8b7c4d612"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_usage_purpose", "usage_operations", type_="check")
    op.drop_constraint("ck_usage_compaction_resource", "usage_operations", type_="check")
    op.create_check_constraint(
        "ck_usage_purpose", "usage_operations", "purpose IN ('reply', 'compaction', 'recap')",
    )
    op.create_check_constraint(
        "ck_usage_compaction_resource", "usage_operations",
        "purpose NOT IN ('compaction', 'recap') OR resource = 'llm'",
    )
    op.create_table(
        "practice_recaps",
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=False),
        sa.Column("conversation_id", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.Text(), server_default="pending", nullable=False),
        sa.Column("generation_token", sa.Text(), nullable=False),
        sa.Column("reset_after_id", sa.BigInteger(), nullable=False),
        sa.Column("source_message_ids", sa.JSON(), nullable=False),
        sa.Column("source_fingerprint", sa.Text(), nullable=False),
        sa.Column("interface_language", sa.Text(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("state IN ('pending', 'submitted', 'ready', 'unavailable')",
                           name="ck_practice_recap_state"),
        sa.CheckConstraint("interface_language IN ('ru', 'uk')",
                           name="ck_practice_recap_language"),
        sa.ForeignKeyConstraint(["session_id"], ["practice_sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["telegram_user_id"], ["users.telegram_user_id"],
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("session_id"),
    )
    op.create_index("ix_practice_recaps_telegram_user_id", "practice_recaps", ["telegram_user_id"])


def downgrade() -> None:
    connection = op.get_bind()
    # Prevent a new recap ledger row from appearing between the guard and constraint changes.
    connection.execute(sa.text("LOCK TABLE usage_operations IN SHARE ROW EXCLUSIVE MODE"))
    has_recap_operations = connection.execute(sa.text(
        "SELECT EXISTS (SELECT 1 FROM usage_operations WHERE purpose = 'recap')"
    )).scalar()
    if has_recap_operations:
        raise RuntimeError(
            "Cannot downgrade while recap usage operations exist; retain the accounting ledger."
        )
    op.drop_index("ix_practice_recaps_telegram_user_id", table_name="practice_recaps")
    op.drop_table("practice_recaps")
    op.drop_constraint("ck_usage_compaction_resource", "usage_operations", type_="check")
    op.drop_constraint("ck_usage_purpose", "usage_operations", type_="check")
    op.create_check_constraint(
        "ck_usage_purpose", "usage_operations", "purpose IN ('reply', 'compaction')",
    )
    op.create_check_constraint(
        "ck_usage_compaction_resource", "usage_operations",
        "purpose != 'compaction' OR resource = 'llm'",
    )

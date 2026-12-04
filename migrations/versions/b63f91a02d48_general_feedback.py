"""Persist optional product feedback and a shared one-time invitation claim.

Revision ID: b63f91a02d48
Revises: a47c8d901e25
"""

import sqlalchemy as sa
from alembic import op

revision = "b63f91a02d48"
down_revision = "a47c8d901e25"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "general_feedback",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("request_id", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("notification_attempted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", "request_id", name="uq_general_feedback_request"),
        sa.CheckConstraint("value IN ('yes', 'partly', 'no')", name="ck_general_feedback_value"),
        sa.CheckConstraint("length(comment) <= 1000", name="ck_general_feedback_comment"),
    )
    op.create_index(
        "ix_general_feedback_user_created", "general_feedback", ["user_id", "created_at"]
    )
    op.create_table(
        "general_feedback_prompts",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "claimed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )


def downgrade() -> None:
    op.drop_table("general_feedback_prompts")
    op.drop_index("ix_general_feedback_user_created", table_name="general_feedback")
    op.drop_table("general_feedback")

"""Add manual pilot access and owner-bound history removal confirmations.

Revision ID: a63b2d0e9381
Revises: f53a1c9d8270
"""

import sqlalchemy as sa
from alembic import op

revision = "a63b2d0e9381"
down_revision = "f53a1c9d8270"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deleted_inputs",
        sa.Column("telegram_chat_id", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("telegram_message_id", sa.BigInteger(), primary_key=True, autoincrement=False),
    )
    op.create_table(
        "access_mutex", sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False)
    )
    op.create_table(
        "access_requests",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        sa.Column(
            "requested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("admitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'revoked')", name="ck_access_requests_status"
        ),
    )
    op.create_table(
        "delete_confirmations",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("deleted_inputs")
    op.drop_table("delete_confirmations")
    op.drop_table("access_requests")
    op.drop_table("access_mutex")

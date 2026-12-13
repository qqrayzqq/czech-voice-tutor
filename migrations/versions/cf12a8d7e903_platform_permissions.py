"""Purpose-specific platform permission and reminder evidence (no historical grants).

Revision ID: cf12a8d7e903
Revises: ce91a7d6b208
"""

import sqlalchemy as sa
from alembic import op

revision = "cf12a8d7e903"
down_revision = "ce91a7d6b208"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "permission_states",
        sa.Column("user_id", sa.BigInteger(), primary_key=True),
        sa.Column("purpose", sa.Text(), primary_key=True),
        sa.Column("granted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.Text(), nullable=False, server_default=""),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_action", sa.Text()),
        sa.CheckConstraint("revision >= 0", name="ck_permission_revision"),
    )
    op.create_table(
        "permission_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("notice_hash", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "action IN ('grant','withdraw','refuse','delivery_blocked')",
            name="ck_permission_action",
        ),
    )
    op.create_index("ix_permission_events_user_id", "permission_events", ["user_id"])


def downgrade():
    op.drop_index("ix_permission_events_user_id", table_name="permission_events")
    op.drop_table("permission_events")
    op.drop_table("permission_states")

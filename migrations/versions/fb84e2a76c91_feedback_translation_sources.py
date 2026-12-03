"""Cache translations of saved corrections, advice and explanations."""

import sqlalchemy as sa
from alembic import op

revision = "fb84e2a76c91"
down_revision = "ea73d4c19560"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "feedback_translations",
        sa.Column("reply_id", sa.BigInteger(),
                  sa.ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("source_key", sa.Text(), primary_key=True),
        sa.Column("language", sa.Text(), primary_key=True),
        sa.Column("start_offset", sa.Integer(), primary_key=True),
        sa.Column("end_offset", sa.Integer(), primary_key=True),
        sa.Column("translation", sa.Text(), nullable=True),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("feedback_translations")

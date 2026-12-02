"""Cache reply translations and reserve translation character budgets."""

import sqlalchemy as sa
from alembic import op

revision = "ea73d4c19560"
down_revision = "d84e71c0a6b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reply_translations",
        sa.Column("reply_id", sa.BigInteger(), sa.ForeignKey("messages.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("language", sa.Text(), primary_key=True),
        sa.Column("start_offset", sa.Integer(), primary_key=True),
        sa.Column("end_offset", sa.Integer(), primary_key=True),
        sa.Column("translation", sa.Text(), nullable=True),
        sa.Column("token", sa.Text(), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table("translation_budgets",
                    sa.Column("bucket", sa.Text(), primary_key=True),
                    sa.Column("used", sa.Integer(), nullable=False))


def downgrade() -> None:
    op.drop_table("reply_translations")
    op.drop_table("translation_budgets")

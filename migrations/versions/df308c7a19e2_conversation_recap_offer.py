"""Remember one recap invitation attempt per conversation reset.

Revision ID: df308c7a19e2
Revises: c7a62f8d091e
"""

import sqlalchemy as sa
from alembic import op

revision = 'df308c7a19e2'
down_revision = 'c7a62f8d091e'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('conversations', sa.Column('recap_offer_reset_after_id', sa.BigInteger(),
                                            nullable=True))


def downgrade() -> None:
    op.drop_column('conversations', 'recap_offer_reset_after_id')

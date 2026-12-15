"""Optional explicit continuation of a recap after a long pause."""

import sqlalchemy as sa
from alembic import op

revision = "af41c27d89e2"
down_revision = "e91b42a63d07"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("messages", sa.Column("recap_previous_id", sa.BigInteger(), nullable=True))
    op.add_column("messages", sa.Column("recap_joined", sa.Boolean(), nullable=True))


def downgrade():
    op.drop_column("messages", "recap_joined")
    op.drop_column("messages", "recap_previous_id")

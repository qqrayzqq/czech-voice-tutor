"""Retain voice seconds for durable pilot quota accounting.

Revision ID: c73c3e1fa492
Revises: a63b2d0e9381
"""

import sqlalchemy as sa
from alembic import op

revision = "c73c3e1fa492"
down_revision = "a63b2d0e9381"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("voice_jobs", sa.Column("duration_seconds", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("voice_jobs", "duration_seconds")

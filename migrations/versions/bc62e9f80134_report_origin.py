"""Preserve the originating report view and accept answer-content reports.

Revision ID: bc62e9f80134
Revises: ab41d8e6f927
"""

import sqlalchemy as sa
from alembic import op

revision = 'bc62e9f80134'
down_revision = 'ab41d8e6f927'
branch_labels = None
depends_on = None

OLD_KINDS = "kind IN ('correction', 'hint', 'translation', 'voice', 'interface')"
NEW_KINDS = "kind IN ('correction', 'hint', 'translation', 'voice', 'interface', 'answer')"


def upgrade() -> None:
    # No default/backfill: a legacy report's originating view is unknown.
    op.add_column('learner_reports', sa.Column('origin_view', sa.Text(), nullable=True))
    op.create_check_constraint('ck_learner_reports_origin', 'learner_reports',
                               "origin_view IN ('corrections', 'reply')")
    op.drop_constraint('ck_learner_reports_kind', 'learner_reports', type_='check')
    op.create_check_constraint('ck_learner_reports_kind', 'learner_reports', NEW_KINDS)


def downgrade() -> None:
    # PostgreSQL rejects this CHECK when answer reports exist. Never erase reports
    # or silently rewrite their category just to permit an older application schema.
    op.drop_constraint('ck_learner_reports_kind', 'learner_reports', type_='check')
    op.create_check_constraint('ck_learner_reports_kind', 'learner_reports', OLD_KINDS)
    op.drop_constraint('ck_learner_reports_origin', 'learner_reports', type_='check')
    op.drop_column('learner_reports', 'origin_view')

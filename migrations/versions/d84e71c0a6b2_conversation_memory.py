"""Add versioned conversation memory and budgeted compaction jobs.

Revision ID: d84e71c0a6b2
Revises: c73c3e1fa492
"""

import sqlalchemy as sa
from alembic import op

revision = 'd84e71c0a6b2'
down_revision = 'c73c3e1fa492'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('conversations', sa.Column('memory', sa.JSON(), nullable=True))
    op.add_column('conversations', sa.Column(
        'memory_through_id', sa.BigInteger(), nullable=False, server_default='0'))
    op.add_column('conversations', sa.Column(
        'memory_version', sa.Integer(), nullable=False, server_default='0'))
    op.create_check_constraint(
        'ck_conversations_memory_through_id', 'conversations', 'memory_through_id >= 0')
    op.create_check_constraint(
        'ck_conversations_memory_version', 'conversations', 'memory_version >= 0')
    op.add_column('usage_operations', sa.Column(
        'purpose', sa.Text(), nullable=False, server_default='reply'))
    op.create_check_constraint(
        'ck_usage_purpose', 'usage_operations', "purpose IN ('reply', 'compaction')")
    op.create_check_constraint(
        'ck_usage_compaction_resource', 'usage_operations',
        "purpose != 'compaction' OR resource = 'llm'")
    op.create_table(
        'compaction_jobs',
        sa.Column('key', sa.Text(), primary_key=True),
        sa.Column('conversation_id', sa.BigInteger(),
                  sa.ForeignKey('conversations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.BigInteger(), nullable=False),
        sa.Column('reset_after_id', sa.BigInteger(), nullable=False),
        sa.Column('base_version', sa.BigInteger(), nullable=False),
        sa.Column('through_id', sa.BigInteger(), nullable=False),
        sa.Column('state', sa.Text(), nullable=False),
        sa.Column('lease_until', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('conversation_id', 'reset_after_id', 'through_id',
                            name='uq_compaction_boundary'),
        sa.CheckConstraint("state IN ('claimed', 'submitted', 'completed', 'failed', 'stale')",
                           name='ck_compaction_state'),
        sa.CheckConstraint('reset_after_id >= 0 AND base_version >= 0 AND through_id > 0',
                           name='ck_compaction_boundary'),
    )
    op.create_index('ix_compaction_jobs_conversation_id', 'compaction_jobs', ['conversation_id'])


def downgrade() -> None:
    op.drop_index('ix_compaction_jobs_conversation_id', table_name='compaction_jobs')
    op.drop_table('compaction_jobs')
    op.drop_constraint('ck_usage_compaction_resource', 'usage_operations', type_='check')
    op.drop_constraint('ck_usage_purpose', 'usage_operations', type_='check')
    op.drop_column('usage_operations', 'purpose')
    op.drop_constraint('ck_conversations_memory_version', 'conversations', type_='check')
    op.drop_constraint('ck_conversations_memory_through_id', 'conversations', type_='check')
    op.drop_column('conversations', 'memory_version')
    op.drop_column('conversations', 'memory_through_id')
    op.drop_column('conversations', 'memory')

"""Add owner beta workflow, safe incidents and an explicit tracking start.

Revision ID: ab41d8e6f927
Revises: df308c7a19e2
"""

import sqlalchemy as sa
from alembic import op

revision = "ab41d8e6f927"
down_revision = "df308c7a19e2"
branch_labels = None
depends_on = None

OLD_EVENTS = (
    "reply_delivered",
    "practice_started",
    "practice_finished",
    "feedback_opened",
    "translation_requested",
    "quota_reached",
    "report_submitted",
    "reminder_sent",
    "reminder_opened",
)
NEW_EVENTS = (
    "text_received",
    "voice_received",
    "feedback_tab_opened",
    "answer_tab_opened",
    "hint_opened",
    "summary_opened",
    "summary_details_opened",
)


def event_check(names):
    return "name IN (" + ", ".join(repr(name) for name in names) + ")"


def upgrade() -> None:
    op.create_table(
        "beta_participant_notes",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("updated_by", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("length(text) <= 2000", name="ck_beta_note_text"),
        sa.CheckConstraint("version >= 1", name="ck_beta_note_version"),
    )
    op.create_table(
        "beta_report_reviews",
        sa.Column(
            "report_id",
            sa.BigInteger(),
            sa.ForeignKey("learner_reports.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.Text(), nullable=False, server_default="new"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("updated_by", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "status IN ('new', 'work', 'check', 'done')", name="ck_beta_review_status"
        ),
        sa.CheckConstraint("length(note) <= 2000", name="ck_beta_review_note"),
        sa.CheckConstraint("version >= 1", name="ck_beta_review_version"),
    )
    op.create_table(
        "beta_incidents",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.telegram_user_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False, server_default="warning"),
        sa.Column("outcome", sa.Text(), nullable=False, server_default="unknown"),
        sa.Column("reply_id", sa.BigInteger(), nullable=True),
        sa.Column("job_id", sa.BigInteger(), nullable=True),
        sa.Column("telegram_message_id", sa.BigInteger(), nullable=True),
        sa.Column("event_key", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("length(category) BETWEEN 1 AND 32", name="ck_beta_incident_category"),
        sa.CheckConstraint("length(code) BETWEEN 1 AND 64", name="ck_beta_incident_code"),
        sa.CheckConstraint("severity IN ('warning', 'error')", name="ck_beta_incident_severity"),
        sa.CheckConstraint(
            "outcome IN ('rejected', 'fallback_text', 'failed', 'unknown', 'accepted')",
            name="ck_beta_incident_outcome",
        ),
        sa.CheckConstraint("length(event_key) BETWEEN 1 AND 160", name="ck_beta_incident_key"),
    )
    op.create_index("ix_beta_incidents_created_at", "beta_incidents", ["created_at"])
    op.create_table(
        "beta_admin_actions",
        sa.Column("request_id", sa.Text(), primary_key=True),
        sa.Column("owner_id", sa.BigInteger(), nullable=False),
        sa.Column("target_user_id", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False, server_default="pending"),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("action IN ('admit', 'revoke')", name="ck_beta_action_action"),
        sa.CheckConstraint("state IN ('pending', 'completed')", name="ck_beta_action_state"),
    )
    op.create_table(
        "beta_tracking_state",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("id = 1", name="ck_beta_tracking_singleton"),
    )
    op.execute("INSERT INTO beta_tracking_state (id) VALUES (1)")
    op.drop_constraint("ck_product_events_name", "product_events", type_="check")
    op.create_check_constraint(
        "ck_product_events_name", "product_events", event_check(OLD_EVENTS + NEW_EVENTS)
    )


def downgrade() -> None:
    # Do not silently erase the new event history merely to restore an older CHECK.
    # A downgrade with new events present is deliberately rejected by PostgreSQL.
    op.drop_constraint("ck_product_events_name", "product_events", type_="check")
    op.create_check_constraint("ck_product_events_name", "product_events", event_check(OLD_EVENTS))
    op.drop_table("beta_tracking_state")
    op.drop_table("beta_admin_actions")
    op.drop_index("ix_beta_incidents_created_at", table_name="beta_incidents")
    op.drop_table("beta_incidents")
    op.drop_table("beta_report_reviews")
    op.drop_table("beta_participant_notes")

"""Accept exact one-to-five star ratings while retaining legacy reviews.

Revision ID: c7a62f8d091e
Revises: b63f91a02d48
"""

from alembic import op

revision = "c7a62f8d091e"
down_revision = "b63f91a02d48"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_general_feedback_value", "general_feedback", type_="check")
    op.create_check_constraint(
        "ck_general_feedback_value",
        "general_feedback",
        "value IN ('1', '2', '3', '4', '5', 'yes', 'partly', 'no')",
    )


def downgrade() -> None:
    # PostgreSQL rejects this downgrade if star reviews exist; never recode or delete them.
    op.drop_constraint("ck_general_feedback_value", "general_feedback", type_="check")
    op.create_check_constraint(
        "ck_general_feedback_value", "general_feedback", "value IN ('yes', 'partly', 'no')"
    )

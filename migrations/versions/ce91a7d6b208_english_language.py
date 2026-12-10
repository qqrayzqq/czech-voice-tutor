"""Allow English interface and feedback without rewriting existing data.

Revision ID: ce91a7d6b208
Revises: bc62e9f80134
"""

import sqlalchemy as sa
from alembic import op

revision = "ce91a7d6b208"
down_revision = "bc62e9f80134"
branch_labels = None
depends_on = None

_CHECKS = (
    ("users", "interface_language", "ck_users_interface_language"),
    ("messages", "feedback_language", "ck_messages_feedback_language"),
    ("practice_recaps", "interface_language", "ck_practice_recap_language"),
)


def upgrade() -> None:
    for table, column, constraint in _CHECKS:
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(constraint, table, f"{column} IN ('ru', 'uk', 'en')")


def downgrade() -> None:
    connection = op.get_bind()
    # Lock before checking so a concurrent English write cannot race the downgrade.
    connection.execute(
        sa.text("LOCK TABLE users, messages, practice_recaps IN ACCESS EXCLUSIVE MODE")
    )
    for table, column, _ in _CHECKS:
        if connection.execute(
            sa.text(f"SELECT EXISTS (SELECT 1 FROM {table} WHERE {column} = 'en')")
        ).scalar():
            raise RuntimeError(
                "English data exists; downgrade would reject saved language settings."
            )
    for table, column, constraint in _CHECKS:
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(constraint, table, f"{column} IN ('ru', 'uk')")

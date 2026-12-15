"""Persist owner audio and allow independent review modes.

Revision ID: e91b42a63d07
Revises: d613a7b9c201
"""

from alembic import op

revision = "e91b42a63d07"
down_revision = "d613a7b9c201"
branch_labels = None
depends_on = None


def location():
    bind = op.get_bind()
    base = bind.exec_driver_sql("SELECT current_schema()").scalar_one()
    name = "cvt_learning" if base == "public" else base + "_learning"
    return bind, bind.dialect.identifier_preparer.quote(name)


def upgrade():
    _, schema = location()
    op.execute(f"DROP INDEX {schema}.open_review")
    op.execute(f"CREATE UNIQUE INDEX open_review ON {schema}.attempt(user_id,card_id,kind) "
               "WHERE kind IN ('scheduled','free') AND finished IS NULL")
    op.execute(f"""CREATE TABLE {schema}.personal_audio (
        user_id BIGINT NOT NULL, digest TEXT NOT NULL, card_id TEXT NOT NULL,
        payload BYTEA NOT NULL, created TEXT NOT NULL,
        PRIMARY KEY(user_id,digest),
        FOREIGN KEY(user_id,card_id) REFERENCES {schema}.card(user_id,id) ON DELETE CASCADE
    )""")


def downgrade():
    bind, schema = location()
    conflict = bind.exec_driver_sql(
        f"SELECT 1 FROM {schema}.attempt WHERE finished IS NULL "
        "AND kind IN ('scheduled','free') GROUP BY user_id,card_id HAVING count(*)>1"
    ).first()
    if conflict:
        raise ValueError("Finish or skip concurrent reviews before downgrade")
    op.execute(f"DROP TABLE {schema}.personal_audio")
    op.execute(f"DROP INDEX {schema}.open_review")
    op.execute(f"CREATE UNIQUE INDEX open_review ON {schema}.attempt(user_id,card_id) "
               "WHERE kind IN ('scheduled','free') AND finished IS NULL")

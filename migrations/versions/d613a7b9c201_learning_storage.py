"""Persistent learning cards, review attempts and practice conversations.

Revision ID: d613a7b9c201
Revises: cf12a8d7e903
"""

from alembic import op

revision = "d613a7b9c201"
down_revision = "cf12a8d7e903"
branch_labels = None
depends_on = None

_SCHEMA = r"""

CREATE TABLE profile (
 user_id BIGINT PRIMARY KEY, language TEXT NOT NULL DEFAULT 'ru',
 level TEXT NOT NULL DEFAULT 'A2', length TEXT NOT NULL DEFAULT 'medium',
 mode TEXT NOT NULL DEFAULT 'text'
);
CREATE TABLE permission (
 user_id BIGINT NOT NULL REFERENCES profile ON DELETE CASCADE,
 purpose TEXT NOT NULL, granted BIGINT NOT NULL, revision BIGINT NOT NULL,
 version TEXT NOT NULL, PRIMARY KEY(user_id,purpose)
);
CREATE TABLE permission_log (
 user_id BIGINT NOT NULL REFERENCES profile ON DELETE CASCADE,
 purpose TEXT NOT NULL, revision BIGINT NOT NULL, action TEXT NOT NULL, version TEXT NOT NULL,
 at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP::text), PRIMARY KEY(user_id,purpose,revision)
);
CREATE TABLE reply (
 user_id BIGINT NOT NULL REFERENCES profile ON DELETE CASCADE,
 id BIGINT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(user_id,id)
);
CREATE TABLE folder (
 user_id BIGINT NOT NULL REFERENCES profile ON DELETE CASCADE,
 id TEXT NOT NULL, parent_id TEXT, name TEXT NOT NULL, name_key TEXT NOT NULL,
 revision BIGINT NOT NULL DEFAULT 1, PRIMARY KEY(user_id,id),
 FOREIGN KEY(user_id,parent_id) REFERENCES folder(user_id,id) ON DELETE CASCADE,
 CHECK(id<>parent_id)
);
CREATE UNIQUE INDEX siblings ON folder(user_id,coalesce(parent_id,''),name_key);
CREATE TABLE card (
 user_id BIGINT NOT NULL REFERENCES profile ON DELETE CASCADE,
 id TEXT NOT NULL, origin TEXT NOT NULL, entry_id TEXT, target_cs TEXT NOT NULL,
 translation TEXT NOT NULL, language TEXT NOT NULL, example_cs TEXT NOT NULL,
 prompt TEXT NOT NULL, sense TEXT NOT NULL, revision BIGINT NOT NULL DEFAULT 1,
 status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','archived')),
 known BIGINT NOT NULL DEFAULT 0, phase TEXT NOT NULL DEFAULT 'new',
 step BIGINT NOT NULL DEFAULT -1 CHECK(step BETWEEN -1 AND 4),
 due_at TEXT NOT NULL, last_grade TEXT, failures BIGINT NOT NULL DEFAULT 0,
 failure_day TEXT, review_error TEXT, quiz_error TEXT,
 PRIMARY KEY(user_id,id), UNIQUE(user_id,sense), UNIQUE(user_id,entry_id)
);
CREATE INDEX queue ON card(user_id,due_at);
CREATE TABLE membership (
 user_id BIGINT NOT NULL, card_id TEXT NOT NULL, folder_id TEXT NOT NULL,
 PRIMARY KEY(user_id,card_id,folder_id),
 FOREIGN KEY(user_id,card_id) REFERENCES card(user_id,id) ON DELETE CASCADE,
 FOREIGN KEY(user_id,folder_id) REFERENCES folder(user_id,id) ON DELETE CASCADE
);
CREATE TABLE attempt (
 user_id BIGINT NOT NULL, id TEXT NOT NULL, card_id TEXT NOT NULL, revision BIGINT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('scheduled','free','quiz','scene')),
 session_id TEXT, position BIGINT NOT NULL DEFAULT 1, language TEXT NOT NULL,
 started TEXT NOT NULL, revealed BIGINT NOT NULL DEFAULT 0,
 finished TEXT, result TEXT, before_due TEXT, after_due TEXT,
 PRIMARY KEY(user_id,id), FOREIGN KEY(user_id,card_id) REFERENCES card(user_id,id)
 ON DELETE CASCADE
);
CREATE INDEX history ON attempt(user_id,card_id,kind);
CREATE INDEX quiz ON attempt(user_id,session_id,position);
CREATE UNIQUE INDEX open_review ON attempt(user_id,card_id)
 WHERE kind IN ('scheduled','free') AND finished IS NULL;
CREATE TABLE receipt (
 user_id BIGINT NOT NULL REFERENCES profile ON DELETE CASCADE, request_id TEXT NOT NULL,
 digest TEXT NOT NULL, response TEXT, at TEXT NOT NULL, PRIMARY KEY(user_id,request_id)
);

ALTER TABLE card ADD COLUMN introduced TEXT;
UPDATE card SET introduced=due_at;
CREATE TABLE conversation (
 user_id BIGINT PRIMARY KEY REFERENCES profile ON DELETE CASCADE,
 revision BIGINT NOT NULL, payload TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE recall (
 user_id BIGINT NOT NULL, card_id TEXT NOT NULL, at TEXT NOT NULL,
 outcome TEXT NOT NULL, next_due TEXT NOT NULL, scene TEXT NOT NULL,
 PRIMARY KEY(user_id,card_id,at),
 FOREIGN KEY(user_id,card_id) REFERENCES card(user_id,id) ON DELETE CASCADE
);
CREATE INDEX recall_date ON recall(user_id,at);

ALTER TABLE card ADD COLUMN rowid BIGINT GENERATED ALWAYS AS IDENTITY;
ALTER TABLE folder ADD COLUMN rowid BIGINT GENERATED ALWAYS AS IDENTITY;
ALTER TABLE membership ADD COLUMN rowid BIGINT GENERATED ALWAYS AS IDENTITY;
"""


def _location():
    bind = op.get_bind()
    base = bind.exec_driver_sql("SELECT current_schema()").scalar_one()
    learning = "cvt_learning" if base == "public" else base + "_learning"
    return bind, bind.dialect.identifier_preparer.quote(learning)


def upgrade():
    bind, schema = _location()
    previous = bind.exec_driver_sql("SHOW search_path").scalar_one()
    op.execute(f"CREATE SCHEMA {schema}")
    op.execute(f"SET LOCAL search_path TO {schema}, pg_catalog")
    for statement in _SCHEMA.split(";"):
        if statement.strip():
            op.execute(statement)
    op.execute("""CREATE TABLE asr_jobs (
        user_id BIGINT NOT NULL REFERENCES profile(user_id) ON DELETE CASCADE,
        request_id TEXT NOT NULL, file_id TEXT, job_id TEXT, state TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(user_id,request_id)
    )""")
    bind.exec_driver_sql("SELECT set_config('search_path', %s, true)", (previous,))


def downgrade():
    _, schema = _location()
    op.execute(f"DROP SCHEMA {schema} CASCADE")

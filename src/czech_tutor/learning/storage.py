"""Learning transactions for the local SQLite pilot and PostgreSQL production."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

APP_ID = 0x41535452
VERSION = 3

_SCHEMA = """
CREATE TABLE profile (
 user_id INTEGER PRIMARY KEY, language TEXT NOT NULL DEFAULT 'ru',
 level TEXT NOT NULL DEFAULT 'A2', length TEXT NOT NULL DEFAULT 'medium',
 mode TEXT NOT NULL DEFAULT 'text'
);
CREATE TABLE permission (
 user_id INTEGER NOT NULL REFERENCES profile ON DELETE CASCADE,
 purpose TEXT NOT NULL, granted INTEGER NOT NULL, revision INTEGER NOT NULL,
 version TEXT NOT NULL, PRIMARY KEY(user_id,purpose)
);
CREATE TABLE permission_log (
 user_id INTEGER NOT NULL REFERENCES profile ON DELETE CASCADE,
 purpose TEXT NOT NULL, revision INTEGER NOT NULL, action TEXT NOT NULL, version TEXT NOT NULL,
 at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(user_id,purpose,revision)
);
CREATE TABLE reply (
 user_id INTEGER NOT NULL REFERENCES profile ON DELETE CASCADE,
 id INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(user_id,id)
);
CREATE TABLE folder (
 user_id INTEGER NOT NULL REFERENCES profile ON DELETE CASCADE,
 id TEXT NOT NULL, parent_id TEXT, name TEXT NOT NULL, name_key TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(user_id,id),
 FOREIGN KEY(user_id,parent_id) REFERENCES folder(user_id,id) ON DELETE CASCADE,
 CHECK(id<>parent_id)
);
CREATE UNIQUE INDEX siblings ON folder(user_id,coalesce(parent_id,''),name_key);
CREATE TABLE card (
 user_id INTEGER NOT NULL REFERENCES profile ON DELETE CASCADE,
 id TEXT NOT NULL, origin TEXT NOT NULL, entry_id TEXT, target_cs TEXT NOT NULL,
 translation TEXT NOT NULL, language TEXT NOT NULL, example_cs TEXT NOT NULL,
 prompt TEXT NOT NULL, sense TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
 status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','archived')),
 known INTEGER NOT NULL DEFAULT 0, phase TEXT NOT NULL DEFAULT 'new',
 step INTEGER NOT NULL DEFAULT -1 CHECK(step BETWEEN -1 AND 4),
 due_at TEXT NOT NULL, last_grade TEXT, failures INTEGER NOT NULL DEFAULT 0,
 failure_day TEXT, review_error TEXT, quiz_error TEXT,
 PRIMARY KEY(user_id,id), UNIQUE(user_id,sense), UNIQUE(user_id,entry_id)
);
CREATE INDEX queue ON card(user_id,due_at);
CREATE TABLE membership (
 user_id INTEGER NOT NULL, card_id TEXT NOT NULL, folder_id TEXT NOT NULL,
 PRIMARY KEY(user_id,card_id,folder_id),
 FOREIGN KEY(user_id,card_id) REFERENCES card(user_id,id) ON DELETE CASCADE,
 FOREIGN KEY(user_id,folder_id) REFERENCES folder(user_id,id) ON DELETE CASCADE
);
CREATE TABLE attempt (
 user_id INTEGER NOT NULL, id TEXT NOT NULL, card_id TEXT NOT NULL, revision INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('scheduled','free','quiz','scene')),
 session_id TEXT, position INTEGER NOT NULL DEFAULT 1, language TEXT NOT NULL,
 started TEXT NOT NULL, revealed INTEGER NOT NULL DEFAULT 0,
 finished TEXT, result TEXT, before_due TEXT, after_due TEXT,
 PRIMARY KEY(user_id,id), FOREIGN KEY(user_id,card_id) REFERENCES card(user_id,id)
 ON DELETE CASCADE
);
CREATE INDEX history ON attempt(user_id,card_id,kind);
CREATE INDEX quiz ON attempt(user_id,session_id,position);
CREATE UNIQUE INDEX open_review ON attempt(user_id,card_id)
 WHERE kind IN ('scheduled','free') AND finished IS NULL;
CREATE TABLE receipt (
 user_id INTEGER NOT NULL REFERENCES profile ON DELETE CASCADE, request_id TEXT NOT NULL,
 digest TEXT NOT NULL, response TEXT, at TEXT NOT NULL, PRIMARY KEY(user_id,request_id)
);
"""
_RECALL = """
ALTER TABLE card ADD COLUMN introduced TEXT;
UPDATE card SET introduced=due_at;
CREATE TABLE conversation (
 user_id INTEGER PRIMARY KEY REFERENCES profile ON DELETE CASCADE,
 revision INTEGER NOT NULL, payload TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE recall (
 user_id INTEGER NOT NULL, card_id TEXT NOT NULL, at TEXT NOT NULL,
 outcome TEXT NOT NULL, next_due TEXT NOT NULL, scene TEXT NOT NULL,
 PRIMARY KEY(user_id,card_id,at),
 FOREIGN KEY(user_id,card_id) REFERENCES card(user_id,id) ON DELETE CASCADE
);
CREATE INDEX recall_date ON recall(user_id,at);
"""
_AUDIO = """
DROP INDEX open_review;
CREATE UNIQUE INDEX open_review ON attempt(user_id,card_id,kind)
 WHERE kind IN ('scheduled','free') AND finished IS NULL;
CREATE TABLE personal_audio (
 user_id INTEGER NOT NULL, digest TEXT NOT NULL, card_id TEXT NOT NULL,
 payload BLOB NOT NULL, created TEXT NOT NULL,
 PRIMARY KEY(user_id,digest),
 FOREIGN KEY(user_id,card_id) REFERENCES card(user_id,id) ON DELETE CASCADE
);
"""


_TABLES = (
    "receipt",
    "attempt",
    "membership",
    "card",
    "folder",
    "reply",
    "permission_log",
    "permission",
    "profile",
)


@contextmanager
def transaction(path: Path, *, write: bool = True):
    from czech_tutor.learning.pg_storage import PostgresStore

    if isinstance(path, PostgresStore):
        with path.transaction(write=write) as db:
            yield db
        return
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def migrate(path: Path, target: int = VERSION):
    """Apply one reversible local revision. The launcher never requests a downgrade."""
    with transaction(path) as db:
        app_id = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if target not in (0, 1, 2, VERSION) or version not in (0, 1, 2, VERSION):
            raise ValueError("Unsupported learning database version")
        if app_id != APP_ID and (
            app_id
            or version
            or db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
        ):
            raise ValueError("Not a learning database")
        if version == target:
            return
        if not version:
            db.execute(f"PRAGMA application_id={APP_ID}")
            for statement in _SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
        if version < 2 and target >= 2:
            for statement in _RECALL.split(";"):
                if statement.strip():
                    db.execute(statement)
        if version < 3 and target >= 3:
            for statement in _AUDIO.split(";"):
                if statement.strip():
                    db.execute(statement)
        if version >= 3 and target < 3:
            if db.execute(
                "SELECT 1 FROM attempt WHERE finished IS NULL "
                "AND kind IN ('scheduled','free') GROUP BY user_id,card_id HAVING count(*)>1"
            ).fetchone():
                raise ValueError("Finish or skip concurrent reviews before downgrade")
            db.execute("DROP TABLE personal_audio")
            db.execute("DROP INDEX open_review")
            db.execute("CREATE UNIQUE INDEX open_review ON attempt(user_id,card_id) "
                       "WHERE kind IN ('scheduled','free') AND finished IS NULL")
        if version >= 2 and target < 2:
            db.execute("ALTER TABLE card DROP COLUMN introduced")
            db.execute("DROP TABLE recall")
            db.execute("DROP TABLE conversation")
        if not target:
            for name in _TABLES:
                db.execute(f"DROP TABLE {name}")
        db.execute(f"PRAGMA user_version={target}")

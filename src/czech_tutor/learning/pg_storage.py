"""PostgreSQL adapter for the learning repository's small SQLite-style SQL surface."""

import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg
from sqlalchemy.engine import make_url


class Row(tuple):
    """Keep the indexed and named access used by the local learning repository."""

    def __new__(cls, names, values):
        row = super().__new__(cls, values)
        row.names = names
        return row

    def keys(self):
        return self.names

    def __getitem__(self, key):
        return super().__getitem__(self.names.index(key) if isinstance(key, str) else key)


def row_factory(cursor):
    names = tuple(column.name for column in cursor.description) if cursor.description else ()
    return lambda values: Row(names, values)


class Connection:
    def __init__(self, raw):
        self.raw = raw

    def execute(self, sql, params=()):
        # Only constant repository SQL reaches here. Learner content stays in parameters.
        sql = sql.replace("? IS NULL", "CAST(? AS TEXT) IS NULL")
        sql = sql.replace("(revealed OR", "(revealed<>0 OR")
        sql = sql.replace(
            "INSERT INTO membership VALUES",
            "INSERT INTO membership(user_id,card_id,folder_id) VALUES",
        )
        if re.match(r"\s*INSERT OR IGNORE\b", sql, re.I):
            sql = re.sub(r"INSERT OR IGNORE", "INSERT", sql, count=1, flags=re.I)
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        if params:
            sql = sql.replace("%", "%%").replace("?", "%s")
            params = tuple(int(value) if isinstance(value, bool) else value for value in params)
        try:
            return self.raw.execute(sql, params or None)
        except psycopg.IntegrityError as exc:
            # Domain code turns these into stable conflict responses. The outer
            # transaction rolls back before the exception leaves the endpoint.
            raise sqlite3.IntegrityError("Learning constraint violation") from exc


@dataclass(frozen=True, repr=False)
class PostgresStore:
    database_url: str

    @contextmanager
    def transaction(self, *, write=True):
        url = make_url(self.database_url).set(drivername="postgresql")
        with psycopg.connect(
            url.render_as_string(hide_password=False), connect_timeout=8, row_factory=row_factory,
        ) as raw:
            raw.execute("SET LOCAL search_path TO cvt_learning, pg_catalog")
            raw.execute("SET LOCAL statement_timeout TO '8s'")
            raw.execute("SET LOCAL lock_timeout TO '5s'")
            # Preserve SQLite's serial accounting across all users, including shared
            # monthly reservations. Profile synchronization can write during reads.
            raw.execute("SELECT pg_advisory_xact_lock(1835360626, 1)")
            yield Connection(raw)

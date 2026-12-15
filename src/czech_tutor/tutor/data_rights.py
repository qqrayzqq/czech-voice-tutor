"""Read-only operator tools. No database or vendor deletion is implemented here."""

import base64
import copy
import json
import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import MetaData, Table, func, inspect, or_, select, tuple_
from sqlalchemy.engine import Connection


class RightsSafetyError(ValueError):
    """An explicit safety precondition is missing."""


# These fields are operational capabilities, not a subject-access payload.
_EXCLUDED = {"processing_token", "processing_lease_until", "token", "lease_token"}
_REVIEW = {
    "users",
    "access_requests",
    "usage_accounts",
    "usage_operations",
    "usage_slots",
    "usage_warnings",
    "deleted_inputs",
    "delete_confirmations",
    "beta_admin_actions",
}


def _scopes(connection: Connection, subject: int):
    if isinstance(subject, bool) or not isinstance(subject, int) or subject <= 0:
        raise RightsSafetyError("A single positive Telegram subject ID is required")
    metadata = MetaData()
    metadata.reflect(connection)
    if (
        connection.dialect.name == "postgresql"
        and connection.dialect.default_schema_name == "public"
        and inspect(connection).has_table("personal_audio", schema="cvt_learning")
    ):
        Table("personal_audio", metadata, schema="cvt_learning",
              autoload_with=connection, resolve_fks=False)
    tables = metadata.tables
    scopes = {}
    for name, table in tables.items():
        identity = next(
            (key for key in ("telegram_user_id", "user_id", "target_user_id") if key in table.c),
            None,
        )
        if identity:
            scopes[name] = table.c[identity] == subject
        elif name == "deleted_inputs" and "telegram_chat_id" in table.c:
            # This bot admits private chats only; private chat ID equals user ID.
            scopes[name] = table.c.telegram_chat_id == subject
    # Traverse only parent -> child, never upward into another subject's records.
    for _ in range(len(tables)):
        additions = {}
        for name, table in tables.items():
            if name in scopes:
                continue
            predicates = []
            for constraint in table.foreign_key_constraints:
                elements = list(constraint.elements)
                parent = elements[0].column.table
                if parent.name not in scopes or parent is table:
                    continue
                left = [element.parent for element in elements]
                right = [element.column for element in elements]
                values = select(*right).where(scopes[parent.name])
                predicates.append(
                    left[0].in_(values) if len(left) == 1 else tuple_(*left).in_(values)
                )
            if predicates:
                additions[name] = or_(*predicates)
        if not additions:
            break
        scopes.update(additions)
    return tables, scopes


def inventory(connection: Connection, subject: int) -> dict:
    """Counts only; unclassified/global stores must be reviewed separately."""
    tables, scopes = _scopes(connection, subject)
    return {
        "subject_id": subject,
        "mode": "dry_run",
        "tables": {
            name: {
                "scope": "subject" if name in scopes else "unclassified",
                "count": connection.scalar(
                    select(func.count()).select_from(table).where(scopes[name])
                )
                if name in scopes
                else None,
            }
            for name, table in sorted(tables.items())
        },
        "limits": [
            "Active DB only; vendors, logs, Telegram and backups need separate review",
            "Unclassified tables and third-party data require operator review",
        ],
    }


def _json_value(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, bytes):
        return {"encoding": "base64", "data": base64.b64encode(value).decode("ascii")}
    raise TypeError("Unsupported export field type")


def export_subject(
    connection: Connection,
    subject: int,
    output: Path,
    *,
    owner_scope: bool,
    confirm_subject: int | None,
) -> None:
    """Private operator-review copy, never an automatically delivered access response."""
    if not owner_scope or confirm_subject != subject:
        raise RightsSafetyError("Owner scope and matching subject confirmation are required")
    tables, scopes = _scopes(connection, subject)
    payload = {"subject_id": subject, "requires_operator_review": True, "tables": {}}
    for name, table in sorted(tables.items()):
        if name not in scopes:
            continue
        columns = [
            column
            for column in table.c
            if column.name not in _EXCLUDED and not column.name.endswith("_token")
        ]
        if columns:
            payload["tables"][name] = [
                dict(row)
                for row in connection.execute(select(*columns).where(scopes[name])).mappings()
            ]
    encoded = json.dumps(payload, default=_json_value, ensure_ascii=False, indent=2)
    # O_EXCL rejects existing files and symlinks. Never overwrite an earlier export.
    descriptor = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(encoded)
    except BaseException:
        Path(output).unlink(missing_ok=True)
        raise


def deletion_plan(connection: Connection, subject: int) -> dict:
    result = inventory(connection, subject)
    result["execution_allowed"] = False
    result["blockers"] = [
        "Approve per-category retention and anti-abuse exceptions",
        "Quiesce in-flight jobs; preserve vendor cleanup identifiers",
        "Record deletion ledger; arrange vendor and backup handling",
    ]
    for name, item in result["tables"].items():
        item["disposition"] = (
            "retention_review"
            if name in _REVIEW or "permission" in name or "consent" in name
            else "content_removal_review"
        )
        if item["scope"] == "unclassified":
            item["disposition"] = "unclassified_review"
    return result


def execute_full_deletion(connection: Connection, subject: int) -> None:
    raise RightsSafetyError("Full deletion is disabled pending retention and anti-abuse review")


def simulate_restore(snapshot: dict, *, erased_subjects: set[int]) -> dict:
    """Synthetic subject-partitioned snapshot only; no provider integration or DB writes."""
    return {
        subject: copy.deepcopy(rows)
        for subject, rows in snapshot.items()
        if subject not in erased_subjects
    }


def retention_dry_run(records: list[dict], *, days: int, now: datetime) -> dict:
    """Synthetic category statistics with an explicit proposed period; never mutate."""
    if isinstance(days, bool) or not isinstance(days, int) or days <= 0:
        raise RightsSafetyError("An explicit positive proposed retention period is required")
    from datetime import timedelta

    cutoff = now - timedelta(days=days)
    return {"total": len(records), "eligible": sum(row["created_at"] < cutoff for row in records)}

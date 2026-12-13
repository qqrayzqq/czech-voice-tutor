"""Local operator CLI. Reads only its dedicated DB variable, never a dotenv file."""

import argparse
import json
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from czech_tutor.tutor.data_rights import (
    RightsSafetyError,
    deletion_plan,
    export_subject,
    inventory,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subject-id", required=True, type=int)
    parser.add_argument(
        "--action", choices=("inventory", "export", "deletion-plan"), default="inventory"
    )
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--owner-scope", action="store_true")
    parser.add_argument("--confirm-subject", type=int)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    engine = None
    try:
        if args.subject_id <= 0:
            raise RightsSafetyError("A positive subject ID is required")
        if args.execute and args.action != "export":
            raise RightsSafetyError("Execution is supported only for a private reviewed export")
        if args.execute and (
            not args.owner_scope or args.confirm_subject != args.subject_id or args.output is None
        ):
            raise RightsSafetyError("Owner scope, matching subject and output path are required")
        raw_url = os.environ.get("CZECH_TUTOR_RIGHTS_DATABASE_URL")
        if not raw_url:
            raise RightsSafetyError("Dedicated rights database environment variable is required")
        url = make_url(raw_url)
        if url.get_backend_name() not in ("postgresql", "sqlite"):
            raise RightsSafetyError("Only PostgreSQL and disposable SQLite fixtures are supported")
        if url.get_backend_name() == "postgresql":
            url = url.set(drivername="postgresql+psycopg")
        engine = create_engine(url, echo=False, hide_parameters=True)
        with engine.connect() as conn:
            if url.get_backend_name() == "postgresql":
                conn = conn.execution_options(isolation_level="REPEATABLE READ")
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                conn.exec_driver_sql("SET LOCAL statement_timeout = '30s'")
            else:
                conn.exec_driver_sql("PRAGMA query_only = ON")
            if args.execute:
                export_subject(
                    conn,
                    args.subject_id,
                    args.output,
                    owner_scope=args.owner_scope,
                    confirm_subject=args.confirm_subject,
                )
                result = {"status": "private_export_created", "requires_operator_review": True}
            else:
                function = deletion_plan if args.action == "deletion-plan" else inventory
                result = function(conn, args.subject_id)
            print(json.dumps(result, ensure_ascii=False))
        return 0
    except RightsSafetyError as error:
        print(str(error), file=sys.stderr)
        return 2
    except Exception:
        # Driver errors can contain URLs, SQL parameters or personal content.
        print("Rights operation failed; no diagnostic payload is printed", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())

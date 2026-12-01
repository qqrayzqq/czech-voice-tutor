"""Manual local usage report; provider billing reads require --reconcile."""

import argparse
import asyncio
import json
import sys
from dataclasses import asdict
from datetime import date


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Report pilot usage without printing identifiers.")
    parser.add_argument("--day", type=date.fromisoformat, required=True)
    parser.add_argument(
        "--reconcile", action="store_true", help="Read existing provider billing data."
    )
    parser.add_argument("--cohort-start", type=date.fromisoformat,
                        help="Include a read-only wave report through --day (Prague dates).")
    args = parser.parse_args(argv)
    if args.cohort_start and args.cohort_start > args.day:
        parser.error("--cohort-start must not follow --day")
    try:
        asyncio.run(_run(args.day, reconcile=args.reconcile, cohort_start=args.cohort_start))
    except Exception:
        print(
            "Usage reporting failed. Check configuration and database availability.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


async def _run(day: date, *, reconcile: bool, cohort_start: date | None = None) -> None:
    # Importing this module never loads credentials or opens a connection.
    import httpx
    from dotenv import load_dotenv

    from czech_tutor.config import Settings
    from czech_tutor.persistence.connection import create_database_engine, create_session_factory
    from czech_tutor.tutor.usage_policy import UsagePolicy
    from czech_tutor.tutor.usage_reconciliation import (
        local_usage_report,
        pilot_wave_report,
        reconcile_day,
    )
    from czech_tutor.tutor.usage_service import UsageGuard

    load_dotenv()
    settings = Settings.from_env()
    engine = create_database_engine(settings.database_url)
    guard = UsageGuard(
        create_session_factory(engine),
        UsagePolicy(
            daily_budget_micro=settings.pilot_daily_budget_micro,
            monthly_budget_micro=settings.pilot_monthly_budget_micro,
        ),
    )
    try:
        result = {"day": day.isoformat()}
        if reconcile:
            async with httpx.AsyncClient() as client:
                result["reconciliation"] = asdict(
                    await reconcile_day(
                        guard,
                        client,
                        day,
                        openrouter_api_key=settings.open_router_api_key,
                        soniox_api_key=settings.soniox_api_key,
                    )
                )
        if cohort_start is not None:
            async with guard.session_factory.begin() as session:
                wave = await pilot_wave_report(session, cohort_start, day, settings.admin_user_ids)
            result["cohort_start"] = cohort_start.isoformat()
            result["cohort"] = asdict(wave)
        result["usage"] = asdict(await local_usage_report(guard, day))
        print(json.dumps(result, ensure_ascii=False))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    main()

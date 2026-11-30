"""Reconcile one local budget day using existing provider billing records."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

import httpx
from sqlalchemy import func, select

from czech_tutor.integrations.usage_queries import (
    fetch_openrouter_receipt,
    fetch_soniox_receipts,
)
from czech_tutor.persistence.models.usage import UsageOperation
from czech_tutor.tutor.usage_service import UsageGuard


@dataclass(frozen=True)
class ReconciliationReport:
    considered: int
    settled: int
    unresolved: int
    soniox_complete: bool


@dataclass(frozen=True)
class LocalUsageReport:
    known: int
    unknown: int
    reserved_micro: int
    known_micro: int
    daily_charge_micro: int
    monthly_charge_micro: int
    daily_budget_micro: int
    monthly_budget_micro: int


async def local_usage_report(guard: UsageGuard, day: date) -> LocalUsageReport:
    async with guard.session_factory.begin() as session:
        rows = (
            (await session.execute(select(UsageOperation).where(UsageOperation.budget_day == day)))
            .scalars()
            .all()
        )
        month_charge = (
            await session.execute(
                select(
                    func.coalesce(
                        func.sum(
                            func.coalesce(UsageOperation.actual_micro, UsageOperation.reserve_micro)
                        ),
                        0,
                    )
                ).where(UsageOperation.budget_month == day.strftime("%Y-%m"))
            )
        ).scalar_one()
        known = [row for row in rows if row.actual_micro is not None]
        unknown = [row for row in rows if row.actual_micro is None]
        actual = sum(row.actual_micro for row in known)
        reserved = sum(row.reserve_micro for row in unknown)
        return LocalUsageReport(
            known=len(known),
            unknown=len(unknown),
            reserved_micro=reserved,
            known_micro=actual,
            daily_charge_micro=actual + reserved,
            monthly_charge_micro=int(month_charge),
            daily_budget_micro=guard.policy.daily_budget_micro,
            monthly_budget_micro=guard.policy.monthly_budget_micro,
        )


async def reconcile_day(
    guard: UsageGuard,
    client: httpx.AsyncClient,
    day: date,
    *,
    openrouter_api_key: str,
    soniox_api_key: str | None = None,
    max_pages: int = 10,
) -> ReconciliationReport:
    async with guard.session_factory.begin() as session:
        operations = (
            (
                await session.execute(
                    select(UsageOperation).where(
                        UsageOperation.budget_day == day,
                        UsageOperation.actual_micro.is_(None),
                        UsageOperation.state.in_(("unknown", "failed", "submitted")),
                    )
                )
            )
            .scalars()
            .all()
        )
    # The transaction is closed before any external request.
    settled = 0
    asr_keys = {}
    for operation in operations:
        if operation.resource == "llm" and operation.external_id:
            receipt = await fetch_openrouter_receipt(
                client, openrouter_api_key, operation.external_id
            )
            if receipt is not None:
                await guard.settle(
                    operation.key,
                    actual_micro=receipt.actual_micro,
                    external_id=receipt.external_id,
                )
                settled += 1
        elif operation.resource == "asr" and operation.key.startswith("asr:voice:"):
            job_id = operation.key.removeprefix("asr:voice:")
            if job_id and job_id.isascii() and job_id.isdigit():
                asr_keys[f"cvt:voice:{job_id}"] = operation.key
    soniox_complete = not asr_keys
    if asr_keys and soniox_api_key:
        # A Prague budget day fits within this explicit three-day UTC window,
        # including the adjacent UTC days where an asynchronous job may finish.
        start = datetime.combine(day, time(), UTC) - timedelta(days=1)
        result = await fetch_soniox_receipts(
            client,
            soniox_api_key,
            start_time=start,
            end_time=start + timedelta(days=3),
            client_reference_ids=set(asr_keys),
            max_pages=max_pages,
        )
        soniox_complete = result.complete
        for reference, receipt in result.receipts.items():
            await guard.settle(asr_keys[reference], actual_micro=receipt.actual_micro)
            settled += 1
    return ReconciliationReport(
        len(operations), settled, len(operations) - settled, soniox_complete
    )

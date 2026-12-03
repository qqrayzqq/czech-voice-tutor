"""Atomic admission and accounting, with no transaction spanning provider calls."""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Literal
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence.models.usage import (
    UsageAccount,
    UsageOperation,
    UsageSlot,
    UsageWarning,
)
from czech_tutor.persistence.usage import ensure_account, get_operation, lock_usage
from czech_tutor.tutor.usage_policy import (
    BudgetWarning,
    Resource,
    UsageLimitError,
    UsagePolicy,
    UsagePurpose,
    UsageRequest,
    UsageSnapshot,
)

PRAGUE = ZoneInfo("Europe/Prague")


def utc(value: datetime | None = None) -> datetime:
    value = value or datetime.now(UTC)
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@dataclass(frozen=True)
class QuotaWindow:
    tier: Literal["trial", "practice", "daily"]
    first_key: str
    current_key: str
    reset_at: datetime | None


def period(account: UsageAccount, now: datetime) -> QuotaWindow:
    start = account.trial_started_at
    trial_end = utc(start) + timedelta(days=1) if start is not None else None
    if trial_end is None or now < trial_end:
        return QuotaWindow("trial", "trial", "trial", trial_end)

    day = now.astimezone(PRAGUE).date()
    key = day.isoformat()
    midnight = datetime.combine(day + timedelta(days=1), time(), PRAGUE).astimezone(UTC)
    week_end = trial_end + timedelta(days=6)
    if now >= week_end:
        return QuotaWindow("daily", key, key, midnight)
    last_package_start = trial_end.astimezone(PRAGUE).date() + timedelta(days=5)
    if day >= last_package_start:
        # Keep the sixth package until the full 168 hours expire. Recording actual
        # Prague dates also counts pre-upgrade rows and preserves today's spend
        # when the smaller regular allowance takes over.
        return QuotaWindow("practice", last_package_start.isoformat(), key, week_end)
    return QuotaWindow("practice", key, key, midnight)


class UsageGuard:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        policy: UsagePolicy,
        *,
        admin_user_ids: frozenset[int] = frozenset(),
    ):
        self.session_factory = session_factory
        self.policy = policy
        self.admin_user_ids = admin_user_ids

    async def reserve(
        self,
        user_id: int,
        key: str,
        kind: Resource,
        *,
        units: int = 1,
        purpose: UsagePurpose = "reply",
        now: datetime | None = None,
    ) -> UsageOperation:
        return (await self.reserve_many(
            user_id, [UsageRequest(key, kind, units, purpose)], now=now
        ))[0]

    async def reserve_many(
        self,
        user_id: int,
        requests: list[UsageRequest],
        *,
        now: datetime | None = None,
    ) -> list[UsageOperation]:
        now = utc(now)
        result = []
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            account = await ensure_account(session, user_id)
            window = period(account, now)
            day = now.astimezone(PRAGUE).date()
            for request in requests:
                old = await get_operation(session, request.key)
                if old is not None:
                    if (old.user_id, old.resource, old.units, old.purpose) != (
                        user_id,
                        request.kind,
                        request.units,
                        request.purpose,
                    ):
                        raise ValueError("Usage key belongs to another request")
                    result.append(old)
                    continue
                snap = await self._snapshot(session, account, now)
                count = getattr(snap, f"{request.kind}_remaining")
                if request.purpose == "reply" and count is not None and count < 1:
                    raise UsageLimitError(f"{request.kind}_quota", snap.reset_at)
                if (
                    request.kind == "asr"
                    and snap.asr_seconds_remaining is not None
                    and snap.asr_seconds_remaining < request.units
                ):
                    raise UsageLimitError("asr_seconds_quota", snap.reset_at)
                reserve = getattr(self.policy, f"{request.kind}_reserve_micro")
                if snap.daily_budget_remaining_micro < reserve:
                    raise UsageLimitError("daily_budget", self._next_day(now))
                if snap.monthly_budget_remaining_micro < reserve:
                    raise UsageLimitError("monthly_budget", self._next_month(now))
                operation = UsageOperation(
                    key=request.key,
                    user_id=user_id,
                    resource=request.kind,
                    purpose=request.purpose,
                    units=request.units,
                    quota_period=window.current_key,
                    budget_day=day,
                    budget_month=day.strftime("%Y-%m"),
                    state="reserved",
                    reserve_micro=reserve,
                    quota_refunded=False,
                )
                session.add(operation)
                await session.flush()
                result.append(operation)
        return result

    async def submit(self, key: str, *, now: datetime | None = None) -> bool:
        now = utc(now)
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            operation = await get_operation(session, key)
            if operation is None or operation.state != "reserved":
                return False
            if operation.resource == "tts":
                times = (
                    (
                        await session.execute(
                            select(UsageOperation.submitted_at)
                            .where(
                                UsageOperation.resource == "tts",
                                UsageOperation.submitted_at
                                > now - timedelta(seconds=self.policy.tts_window_seconds),
                            )
                            .order_by(UsageOperation.submitted_at)
                        )
                    )
                    .scalars()
                    .all()
                )
                if len(times) >= self.policy.tts_window_limit:
                    retry = (
                        utc(times[0]) + timedelta(seconds=self.policy.tts_window_seconds)
                        if times
                        else None
                    )
                    raise UsageLimitError("tts_rate", retry)
            operation.state = "submitted"
            operation.submitted_at = now
        return True

    async def settle(
        self,
        key: str,
        *,
        actual_micro: int | None,
        external_id: str | None = None,
        now: datetime | None = None,
    ) -> None:
        if actual_micro is not None and actual_micro < 0:
            raise ValueError("Actual usage cost must be non-negative")
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            operation = await get_operation(session, key)
            if (
                operation is None
                or operation.state == "cancelled"
                or operation.actual_micro is not None
            ):
                return
            operation.actual_micro = actual_micro
            operation.external_id = external_id or operation.external_id
            operation.state = "settled" if actual_micro is not None else "unknown"

    async def fail(self, key: str, *, known_cost_micro: int | None = None) -> None:
        if known_cost_micro is not None and known_cost_micro < 0:
            raise ValueError("Actual usage cost must be non-negative")
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            operation = await get_operation(session, key)
            if operation is None or operation.state == "cancelled":
                return
            operation.quota_refunded = True
            if known_cost_micro is not None and operation.actual_micro is None:
                operation.actual_micro = known_cost_micro
            operation.state = "failed"

    async def cancel(self, key: str) -> None:
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            operation = await get_operation(session, key)
            if operation is not None and operation.state == "reserved":
                operation.state = "cancelled"
                operation.quota_refunded = True
                operation.actual_micro = 0

    async def delivered(self, user_id: int, *, now: datetime | None = None) -> None:
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            account = await ensure_account(session, user_id)
            if account.trial_started_at is None:
                account.trial_started_at = utc(now)

    async def snapshot(self, user_id: int, *, now: datetime | None = None) -> UsageSnapshot:
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            account = (await session.execute(
                select(UsageAccount).where(UsageAccount.user_id == user_id)
            )).scalar_one_or_none()
            if account is None:
                account = UsageAccount(user_id=user_id)
            return await self._snapshot(session, account, utc(now))

    async def _snapshot(self, session, account, now) -> UsageSnapshot:
        window = period(account, now)
        kind = window.tier
        day = now.astimezone(PRAGUE).date()
        month = day.strftime("%Y-%m")
        personal = and_(
            UsageOperation.user_id == account.user_id,
            UsageOperation.quota_period.between(window.first_key, window.current_key),
            UsageOperation.quota_refunded.is_(False),
            UsageOperation.purpose == "reply",
        )
        charge = func.coalesce(UsageOperation.actual_micro, UsageOperation.reserve_micro)
        # One round trip for personal counters and both shared budgets. Keep money
        # independent of quota refunds; a refunded request may still have a real cost.
        asr_count, seconds, llm_count, tts_count, daily, monthly = (
            await session.execute(
                select(
                    func.count().filter(personal, UsageOperation.resource == "asr"),
                    func.coalesce(func.sum(UsageOperation.units).filter(
                        personal, UsageOperation.resource == "asr"
                    ), 0),
                    func.count().filter(personal, UsageOperation.resource == "llm"),
                    func.count().filter(personal, UsageOperation.resource == "tts"),
                    func.coalesce(func.sum(charge).filter(UsageOperation.budget_day == day), 0),
                    func.coalesce(func.sum(charge).filter(UsageOperation.budget_month == month), 0),
                ).where(
                    or_(personal, UsageOperation.budget_month == month,
                        UsageOperation.budget_day == day),
                )
            )
        ).one()
        admin = account.user_id in self.admin_user_ids
        return UsageSnapshot(
            period="admin" if admin else ("daily" if kind == "practice" else kind),
            practice_day=kind == "practice" and not admin,
            reset_at=None if admin else window.reset_at,
            asr_remaining=None if admin else max(
                0, getattr(self.policy, f"{kind}_asr") - asr_count
            ),
            asr_seconds_remaining=None if admin else max(
                0, getattr(self.policy, f"{kind}_seconds") - seconds
            ),
            llm_remaining=None if admin else max(
                0, getattr(self.policy, f"{kind}_llm") - llm_count
            ),
            tts_remaining=None if admin else max(
                0, getattr(self.policy, f"{kind}_tts") - tts_count
            ),
            daily_budget_remaining_micro=max(0, self.policy.daily_budget_micro - daily),
            monthly_budget_remaining_micro=max(0, self.policy.monthly_budget_micro - monthly),
        )

    async def take_budget_warnings(self, *, now: datetime | None = None) -> list[BudgetWarning]:
        """Commit notification attempts before sending; transport delivery is best effort."""
        now = utc(now)
        day = now.astimezone(PRAGUE).date()
        warnings = []
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            charge = func.coalesce(UsageOperation.actual_micro, UsageOperation.reserve_micro)
            for scope, period_key, predicate, limit, reset in (
                (
                    "daily",
                    f"daily:{day.isoformat()}",
                    UsageOperation.budget_day == day,
                    self.policy.daily_budget_micro,
                    self._next_day(now),
                ),
                (
                    "monthly",
                    f"monthly:{day.strftime('%Y-%m')}",
                    UsageOperation.budget_month == day.strftime("%Y-%m"),
                    self.policy.monthly_budget_micro,
                    self._next_month(now),
                ),
            ):
                if limit <= 0:
                    continue
                spent = (
                    await session.execute(
                        select(func.coalesce(func.sum(charge), 0)).where(predicate)
                    )
                ).scalar_one()
                attempted = set(
                    (
                        await session.execute(
                            select(UsageWarning.threshold).where(
                                UsageWarning.period_key == period_key
                            )
                        )
                    ).scalars()
                )
                crossed = [value for value in (70, 90) if spent * 100 >= limit * value]
                fresh = [value for value in crossed if value not in attempted]
                for value in fresh:
                    session.add(UsageWarning(period_key=period_key, threshold=value))
                if fresh:
                    warnings.append(
                        BudgetWarning(
                            scope=scope,
                            threshold=max(fresh),
                            spent_micro=spent,
                            limit_micro=limit,
                            reset_at=reset,
                        )
                    )
        return warnings

    async def acquire_slot(
        self,
        user_id: int,
        request_key: str,
        *,
        now: datetime | None = None,
    ) -> str | None:
        now = utc(now)
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            await session.execute(delete(UsageSlot).where(UsageSlot.expires_at <= now))
            existing = (
                await session.execute(
                    select(UsageSlot).where(
                        UsageSlot.request_key == request_key,
                    )
                )
            ).scalar_one_or_none()
            if existing:
                if existing.user_id != user_id:
                    raise ValueError("Usage slot belongs to another user")
                return existing.token
            count = (
                await session.execute(select(func.count()).select_from(UsageSlot))
            ).scalar_one()
            if count >= self.policy.concurrency:
                return None
            token = uuid4().hex
            session.add(
                UsageSlot(
                    token=token,
                    user_id=user_id,
                    request_key=request_key,
                    expires_at=now + timedelta(seconds=self.policy.slot_seconds),
                )
            )
            return token

    async def acquire_compaction_slot(
        self, user_id: int, key: str, *, now: datetime | None = None,
    ) -> str | None:
        return await self._acquire_background_slot(user_id, key, "compaction", now=now)

    async def acquire_recap_slot(
        self, user_id: int, key: str, *, now: datetime | None = None,
    ) -> str | None:
        return await self._acquire_background_slot(user_id, key, "recap", now=now)

    async def _acquire_background_slot(
        self,
        user_id: int,
        key: str,
        namespace: str,
        *,
        now: datetime | None = None,
    ) -> str | None:
        """Leave chat capacity and admit one recap or memory compactor globally."""
        now = utc(now)
        request_key = namespace + ":" + key
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            await session.execute(delete(UsageSlot).where(UsageSlot.expires_at <= now))
            existing = (await session.execute(
                select(UsageSlot).where(UsageSlot.request_key == request_key)
            )).scalar_one_or_none()
            if existing is not None:
                if existing.user_id != user_id:
                    raise ValueError("Usage slot belongs to another user")
                return None
            count, compactions = (await session.execute(select(
                func.count(),
                func.count().filter(
                    UsageSlot.request_key.startswith("compaction:")
                    | UsageSlot.request_key.startswith("recap:")
                ),
            ).select_from(UsageSlot))).one()
            if compactions or self.policy.concurrency - count < 2:
                return None
            token = uuid4().hex
            session.add(UsageSlot(
                token=token,
                request_key=request_key,
                user_id=user_id,
                expires_at=now + timedelta(seconds=self.policy.slot_seconds),
            ))
            return token

    async def release_slot(self, token: str) -> None:
        async with self.session_factory.begin() as session:
            await lock_usage(session)
            await session.execute(delete(UsageSlot).where(UsageSlot.token == token))

    @staticmethod
    def _next_day(now):
        day = now.astimezone(PRAGUE).date() + timedelta(days=1)
        return datetime.combine(day, time(), PRAGUE).astimezone(UTC)

    @staticmethod
    def _next_month(now):
        local = now.astimezone(PRAGUE)
        year = local.year + (local.month == 12)
        month = local.month % 12 + 1
        return datetime(year, month, 1, tzinfo=PRAGUE).astimezone(UTC)

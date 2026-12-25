"""Owner workflow boundaries, optimistic edits and durable access actions."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence.beta import iso, report_snapshot
from czech_tutor.persistence.models import (
    BetaAdminAction,
    BetaIncident,
    BetaParticipantNote,
    BetaReportReview,
    LearnerReport,
    User,
)
from czech_tutor.tutor.access_service import AccessService
from czech_tutor.tutor.usage_service import UsageGuard

OWNER_ID = 685080601
logger = logging.getLogger(__name__)


class BetaConflict(Exception):
    """An editor version or an immutable action identity no longer matches."""


class BetaNotFound(Exception):
    """The selected learner/report no longer exists."""


def note_snapshot(row: BetaParticipantNote | None) -> dict:
    return {
        "text": row.text if row else "",
        "version": row.version if row else 0,
        "updated_at": iso(row.updated_at) if row else None,
    }


async def save_note(
    sessions: async_sessionmaker[AsyncSession],
    user_id: int,
    text: str,
    version: int,
) -> dict:
    async with sessions.begin() as session:
        # Parent row serializes the first write too; a nonexistent note cannot be row-locked.
        parent = (
            await session.execute(
                select(User.telegram_user_id)
                .where(User.telegram_user_id == user_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if parent is None:
            raise BetaNotFound
        row = (
            await session.execute(
                select(BetaParticipantNote).where(BetaParticipantNote.user_id == user_id)
            )
        ).scalar_one_or_none()
        if (row.version if row else 0) != version:
            raise BetaConflict
        now = datetime.now(UTC)
        if row is None:
            row = BetaParticipantNote(
                user_id=user_id, text=text, version=1, updated_at=now, updated_by=OWNER_ID
            )
            session.add(row)
        else:
            row.text, row.version, row.updated_at, row.updated_by = text, version + 1, now, OWNER_ID
        await session.flush()
        return note_snapshot(row)


async def save_review(
    sessions: async_sessionmaker[AsyncSession],
    report_id: int,
    status: str,
    note: str,
    version: int,
) -> dict:
    async with sessions.begin() as session:
        report = (
            await session.execute(
                select(LearnerReport).where(LearnerReport.id == report_id).with_for_update()
            )
        ).scalar_one_or_none()
        if report is None:
            raise BetaNotFound
        row = (
            await session.execute(
                select(BetaReportReview).where(BetaReportReview.report_id == report_id)
            )
        ).scalar_one_or_none()
        if (row.version if row else 0) != version:
            raise BetaConflict
        now = datetime.now(UTC)
        if row is None:
            row = BetaReportReview(
                report_id=report_id,
                status=status,
                note=note,
                version=1,
                updated_at=now,
                updated_by=OWNER_ID,
            )
            session.add(row)
        else:
            row.status, row.note = status, note
            row.version, row.updated_at, row.updated_by = version + 1, now, OWNER_ID
        await session.flush()
        return report_snapshot(report, row)


async def change_access(
    sessions: async_sessionmaker[AsyncSession],
    access_service: AccessService,
    user_id: int,
    action: str,
    request_id: str,
    notify: Callable[[int], Awaitable[None]] | None,
) -> dict:
    async with sessions.begin() as session:
        inserted = (
            await session.execute(
                insert(BetaAdminAction)
                .values(
                    request_id=request_id,
                    owner_id=OWNER_ID,
                    target_user_id=user_id,
                    action=action,
                    state="pending",
                    result={"status": "pending", "notification": "not_attempted"},
                )
                .on_conflict_do_nothing(index_elements=["request_id"])
                .returning(BetaAdminAction.request_id)
            )
        ).scalar_one_or_none()
        row = (
            await session.execute(
                select(BetaAdminAction)
                .where(BetaAdminAction.request_id == request_id)
                .with_for_update()
            )
        ).scalar_one()
        if (row.owner_id, row.target_user_id, row.action) != (OWNER_ID, user_id, action):
            raise BetaConflict
        if inserted is None:
            return {**row.result, "replayed": True}
        if action == "admit":
            status = await access_service.review_in_session(
                session, user_id, allow_readmission=True
            )
        else:
            status = await access_service.revoke_in_session(session, user_id)
        # Persist an uncertain notification before starting any network operation. A crash or
        # duplicate request cannot cause a second welcome, even if acceptance was never recorded.
        should_notify = action == "admit" and status == "approved" and notify is not None
        result = {"status": status, "notification": "unknown" if should_notify else "not_attempted"}
        row.state, row.result = "completed", result
    if should_notify:
        try:
            async with asyncio.timeout(10):
                await notify(user_id)
        except Exception:
            logger.warning("Beta admission notification outcome unknown user_id=%s", user_id)
        else:
            result = {**result, "notification": "sent"}
            async with sessions.begin() as session:
                await session.execute(
                    update(BetaAdminAction)
                    .where(BetaAdminAction.request_id == request_id)
                    .values(result=result)
                )
    return {**result, "replayed": False}


DEFINITIONS = {
    "incoming": "Входы за период: новые события text_received/voice_received с начала учёта; "
    "У администраторов добавлены сохранённые входящие без события. "
    "Голосовая расшифровка не второй вход. Lifetime: сохранённые Telegram "
    "идентификаторы Message/VoiceJob, без команд и синтетических входов.",
    "opens": "Разбор считается только при открытии вкладки с ошибками в собственном доставленном "
    "ответе. Текст ответа и советы без ошибок не считаются. Новые типы открытий доступны "
    "с начала учёта; старые сохранённые события могут быть раньше. Каждый тип открытия "
    "одного ответа, пояснения или итога — не чаще одного раза за календарный день Europe/Prague. "
    "Старые UTC-ключи не переписываются; повтор определяется по пражскому дню времени события. "
    "Открытие не доказывает прочтения или прослушивания.",
    "delivery": "Доставка — подтверждённое принятие Telegram API, не отметка о прочтении. "
    "Unknown не считается подтверждённой доставкой.",
    "history": "Учебная история может быть удалена; старые события не восстановлены. "
    "Практика — валидный вход и подтверждённый ответ. Дни Europe/Prague. "
    "Обращения/отзывы: последние100 за всё время; события/сбои: выбранный период. "
    "Расходы по ресурсам: текущий месяц; actual приложения не счёт провайдера.",
}


async def load_dashboard(
    sessions: async_sessionmaker[AsyncSession],
    access_service: AccessService,
    usage_guard: UsageGuard,
    *,
    days: int = 7,
    offset: int = 0,
    now: datetime | None = None,
) -> dict:
    from czech_tutor.persistence import beta

    now = now or datetime.now(UTC)
    start = beta.period_start(now, days)
    excluded = {OWNER_ID}
    private = excluded | set(access_service.admin_user_ids)
    # Canonical budget guard owns monetary semantics. No transaction spans its separate lock.
    snapshot = await usage_guard.snapshot(OWNER_ID, now=now)
    async with sessions.begin() as session:
        tracking = await beta.tracking_since(session)
        participants, truncated = await beta.participants(
            session, access_service, excluded, start, now, offset=offset
        )
        return {
            "owner_id": OWNER_ID,
            "generated_at": iso(now),
            "timezone": "Europe/Prague",
            "days": days,
            "tracking_since": tracking,
            "overview": await beta.overview(session, access_service, excluded, start, now),
            "participants": participants,
            "participants_offset": offset,
            "participants_truncated": truncated or offset > 0,
            "participants_more": truncated,
            **await beta.feeds(session, private, start, now),
            "costs": await beta.costs(session, usage_guard, snapshot, now),
            "definitions": DEFINITIONS,
        }


async def load_participant(
    sessions: async_sessionmaker[AsyncSession],
    access_service: AccessService,
    usage_guard: UsageGuard,
    user_id: int,
    *,
    days: int = 7,
    now: datetime | None = None,
) -> dict:
    from czech_tutor.persistence import beta
    from czech_tutor.tutor.profile_service import load_profile_usage

    now = now or datetime.now(UTC)
    start = beta.period_start(now, days)
    excluded = {OWNER_ID}
    private = excluded | set(access_service.admin_user_ids)
    async with sessions.begin() as session:
        tracking = await beta.tracking_since(session)
        participants, _ = await beta.participants(
            session, access_service, excluded, start, now, user_id=user_id
        )
        if not participants:
            raise BetaNotFound
        result = participants[0]
        result["lifetime_stats"] = (
            await beta.stats_for(session, [user_id], None, now, lifetime=True)
        )[user_id]
        result["timeline"], result["timeline_truncated"] = await beta.timeline(
            session, user_id, start, now
        )
        result.update(await beta.feeds(session, private, start, now, user_id=user_id))
        result.update(
            tracking_since=tracking,
            definitions=DEFINITIONS,
            days=days,
            timezone="Europe/Prague",
            generated_at=iso(now),
        )
    result["usage"] = (await load_profile_usage(usage_guard, user_id)).model_dump(mode="json")
    return result


async def prune_incidents(
    sessions: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
    limit: int = 500,
) -> int:
    """Delete at most one bounded batch of diagnostics older than 30 days."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
        raise ValueError("Incident cleanup limit must be between 1 and 500")
    now = now or datetime.now(UTC)
    old_ids = (
        select(BetaIncident.id)
        .where(
            BetaIncident.created_at < now - timedelta(days=30),
        )
        .order_by(BetaIncident.created_at, BetaIncident.id)
        .limit(limit)
    )
    async with sessions.begin() as session:
        removed = await session.execute(
            delete(BetaIncident).where(BetaIncident.id.in_(old_ids)).returning(BetaIncident.id)
        )
        return len(removed.scalars().all())

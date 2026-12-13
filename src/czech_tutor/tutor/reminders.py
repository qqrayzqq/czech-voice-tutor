"""Bounded, opt-in practice reminders without model calls or open network transactions."""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence.models import Conversation, Message, User
from czech_tutor.persistence.models.permission import PermissionEvent
from czech_tutor.persistence.models.reminder import ReminderDelivery, ReminderPreference
from czech_tutor.tutor.permissions import (
    NOTICE_VERSION,
    REMINDER_NOTICE,
    StalePermission,
    append_permission_event,
    language_key,
)
from czech_tutor.tutor.product_events import record_product_event
from czech_tutor.tutor.reminder_copy import next_token, reminder_text
from czech_tutor.tutor.reminder_schemas import ReminderSettings, UpdateReminders

logger = logging.getLogger(__name__)
Sessions = async_sessionmaker[AsyncSession]
AccessCheck = Callable[[int], Awaitable[bool]]


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _settings(row: ReminderPreference | None) -> ReminderSettings:
    if row is None:
        return ReminderSettings()
    return ReminderSettings(
        enabled=row.enabled,
        revision=row.revision,
        days=row.days,
        time=row.time,
        timezone=row.timezone,
        snoozed_until=_utc(row.snoozed_until) if row.snoozed_until else None,
    )


async def load_reminders(sessions: Sessions, user_id: int) -> ReminderSettings | None:
    async with sessions.begin() as session:
        user = await session.get(User, user_id)
        if user is None:
            return None
        language = language_key(user.interface_language)
        return _settings(await session.get(ReminderPreference, user_id)).model_copy(update={
            'permission_version': NOTICE_VERSION, 'permission_notice': REMINDER_NOTICE[language],
            'permission_language': language,
            'permission_granted': await reminder_permission_granted(session, user_id),
        })


async def _locked_preference(
    session: AsyncSession,
    user_id: int,
    *,
    create: bool = True,
) -> ReminderPreference | None:
    # All mutations lock the parent before child rows and their FK checks.
    user = (
        await session.execute(
            select(User).where(User.telegram_user_id == user_id).with_for_update()
        )
    ).scalar_one_or_none()
    if user is None:
        return None
    if create:
        await session.execute(
            insert(ReminderPreference)
            .values(user_id=user_id)
            .on_conflict_do_nothing(index_elements=["user_id"])
        )
    return (
        await session.execute(
            select(ReminderPreference)
            .where(ReminderPreference.user_id == user_id)
            .with_for_update()
        )
    ).scalar_one_or_none()


async def save_reminders(
    sessions: Sessions,
    user_id: int,
    patch: UpdateReminders,
    *,
    source: str = "api",
    require_permission: bool = False,
) -> ReminderSettings | None:
    async with sessions.begin() as session:
        row = await _locked_preference(session, user_id)
        if row is None:
            return None
        updates = patch.model_dump(exclude_unset=True)
        version = updates.pop('permission_version', None)
        shown_language = updates.pop('permission_language', None)
        expected_revision = updates.pop('expected_revision', None)
        enabling = updates.get('enabled') is True
        withdrawing = updates.get('enabled') is False
        if not withdrawing and (expected_revision is not None or (
                enabling and (require_permission or version == NOTICE_VERSION))):
            if expected_revision != row.revision:
                raise StalePermission('Reminder settings changed; reload before enabling.')
        if enabling and require_permission and version != NOTICE_VERSION:
            raise StalePermission('Current reminder permission notice is required.')
        merged = ReminderSettings.model_validate(_settings(row).model_dump() | updates)
        if ('enabled' in updates and (
            (not merged.enabled and row.enabled)
            or (merged.enabled and version == NOTICE_VERSION
                and (not row.enabled or not await reminder_permission_granted(session, user_id)))
        )):
            user = await session.get(User, user_id)
            append_permission_event(session, user_id, 'practice_reminders',
                                    'grant' if merged.enabled else 'withdraw',
                                    shown_language or user.interface_language, source)
        for key in updates:
            setattr(row, key, getattr(merged, key))
        if updates:
            row.revision += 1
        if updates.get("enabled") is True:
            row.snoozed_until = None
        await session.flush()
        user = await session.get(User, user_id)
        language = language_key(user.interface_language)
        return _settings(row).model_copy(update={
            'permission_version': NOTICE_VERSION, 'permission_notice': REMINDER_NOTICE[language],
            'permission_language': language,
            'permission_granted': await reminder_permission_granted(session, user_id),
        })


async def snooze_reminders(
    sessions: Sessions,
    user_id: int,
    days: int,
    *,
    now: datetime | None = None,
) -> ReminderSettings | None:
    if days not in (1, 7):
        raise ValueError("Snooze must be one or seven days.")
    async with sessions.begin() as session:
        row = await _locked_preference(session, user_id)
        if row is None:
            return None
        row.snoozed_until = _utc(now or datetime.now(UTC)) + timedelta(days=days)
        row.revision += 1
        return _settings(row)


def due_local_date(settings: ReminderSettings, now: datetime) -> date | None:
    now = _utc(now)
    if not settings.enabled or (settings.snoozed_until and now < _utc(settings.snoozed_until)):
        return None
    zone = ZoneInfo(settings.timezone)
    local = now.astimezone(zone)
    if local.weekday() not in settings.days or not 8 <= local.hour < 21:
        return None
    hour, minute = map(int, settings.time.split(":"))
    scheduled = datetime.combine(local.date(), time(hour, minute), zone)
    # Reject nonexistent local wall times rather than silently moving a notification.
    if scheduled.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != scheduled.replace(
        tzinfo=None
    ):
        return None
    delay = now - scheduled.astimezone(UTC)
    return local.date() if timedelta(0) <= delay < timedelta(minutes=60) else None


async def _practiced_today(
    session: AsyncSession,
    user_id: int,
    day: date,
    timezone: str,
) -> bool:
    zone = ZoneInfo(timezone)
    start = datetime.combine(day, time.min, zone).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time.min, zone).astimezone(UTC)
    return (
        await session.execute(
            select(Message.id)
            .join(Conversation)
            .where(
                Conversation.telegram_user_id == user_id,
                Message.role == "assistant",
                Message.telegram_message_id.is_not(None),
                Message.created_at >= start,
                Message.created_at < end,
            )
            .limit(1)
        )
    ).scalar_one_or_none() is not None


async def has_practice_quota(usage_guard, user_id: int) -> bool:
    if usage_guard is None:
        return True
    snapshot = await usage_guard.snapshot(user_id)
    reserve = getattr(usage_guard.policy, "llm_reserve_micro", 10_000)
    return (
        (snapshot.llm_remaining is None or snapshot.llm_remaining > 0)
        and snapshot.daily_budget_remaining_micro >= reserve
        and snapshot.monthly_budget_remaining_micro >= reserve
    )


def reminder_keyboard(token: str, language: str) -> InlineKeyboardMarkup:
    labels = (
        ("Start", "Later", "Turn off")
        if language == "en"
        else ("Почати", "Пізніше", "Вимкнути")
        if language == "uk"
        else ("Начать", "Позже", "Отключить")
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=label, callback_data=f"remind:{action}:{token}")
                for label, action in zip(labels, ("start", "later", "off"), strict=True)
            ]
        ]
    )


async def _latest_sent(session, user_id: int) -> str | None:
    return (
        await session.execute(
            select(ReminderDelivery.token)
            .where(ReminderDelivery.user_id == user_id, ReminderDelivery.state == "sent")
            .order_by(ReminderDelivery.sent_at.desc(), ReminderDelivery.local_date.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _claim(sessions: Sessions, user_id: int, now: datetime) -> str | None:
    async with sessions.begin() as session:
        row = await _locked_preference(session, user_id, create=False)
        if row is None or (day := due_local_date(_settings(row), now)) is None:
            return None
        if await _practiced_today(session, user_id, day, row.timezone):
            return None
        token = next_token(await _latest_sent(session, user_id))
        return (
            await session.execute(
                insert(ReminderDelivery)
                .values(
                    user_id=user_id,
                    local_date=day,
                    token=token,
                    state="claimed",
                    preference_revision=row.revision,
                    created_at=now,
                )
                .on_conflict_do_nothing(index_elements=["user_id", "local_date"])
                .returning(ReminderDelivery.token)
            )
        ).scalar_one_or_none()


async def reminder_permission_granted(session, user_id: int) -> bool:
    event = (await session.execute(select(PermissionEvent).where(
        PermissionEvent.user_id == user_id, PermissionEvent.purpose == 'practice_reminders',
    ).order_by(PermissionEvent.id.desc()).limit(1))).scalar_one_or_none()
    return bool(event and event.action == 'grant' and event.version == NOTICE_VERSION)


async def _ready(
    sessions: Sessions,
    user_id: int,
    token: str,
    now: datetime,
    *,
    require_permission: bool = False,
) -> str | None:
    async with sessions.begin() as session:
        row = await _locked_preference(session, user_id, create=False)
        if row is None:
            return None
        delivery = (
            await session.execute(
                select(ReminderDelivery)
                .where(
                    ReminderDelivery.user_id == user_id,
                    ReminderDelivery.token == token,
                    ReminderDelivery.state == "claimed",
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        user = await session.get(User, user_id)
        if row is None or delivery is None or user is None:
            return None
        if (
            row.revision != delivery.preference_revision
            or (require_permission and not await reminder_permission_granted(session, user_id))
            or due_local_date(_settings(row), now) != delivery.local_date
            or await _practiced_today(session, user_id, delivery.local_date, row.timezone)
        ):
            delivery.state = "skipped"
            return None
        return user.interface_language if user.interface_language in {"ru", "uk", "en"} else "ru"


async def _complete(
    sessions: Sessions,
    user_id: int,
    token: str,
    state: str,
    now: datetime,
    *,
    blocked: bool = False,
) -> None:
    async with sessions.begin() as session:
        preference = await _locked_preference(session, user_id, create=False)
        if preference is None:
            return
        row = (
            await session.execute(
                select(ReminderDelivery)
                .where(
                    ReminderDelivery.user_id == user_id,
                    ReminderDelivery.token == token,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is not None:
            row.state = state
            row.sent_at = now if state == "sent" else None
            if state == "sent":
                await record_product_event(session, user_id, "reminder_sent", token, now=now)
        if blocked:
            if preference.enabled:
                user = await session.get(User, user_id)
                append_permission_event(session, user_id, 'practice_reminders',
                                        'delivery_blocked', user.interface_language, 'scheduler')
            preference.enabled = False
            preference.revision += 1


async def run_reminders(
    sessions: Sessions,
    bot,
    *,
    is_allowed: AccessCheck,
    usage_guard=None,
    require_permission: bool = False,
    now: datetime | None = None,
) -> dict[str, int]:
    now = _utc(now or datetime.now(UTC))
    counts = {"sent": 0, "skipped": 0, "failed": 0}
    async with sessions.begin() as session:
        candidates = list(
            (
                await session.execute(
                    select(ReminderPreference.user_id)
                    .where(ReminderPreference.enabled.is_(True))
                    .order_by(ReminderPreference.user_id)
                    .limit(100)
                )
            ).scalars()
        )
    for user_id in candidates:
        try:
            if not await is_allowed(user_id) or not await has_practice_quota(usage_guard, user_id):
                counts["skipped"] += 1
                continue
            token = await _claim(sessions, user_id, now)
            if token is None:
                counts["skipped"] += 1
                continue
            # Recheck persisted preferences/access after the durable claim, before network I/O.
            if not await is_allowed(user_id) or not await has_practice_quota(usage_guard, user_id):
                await _complete(sessions, user_id, token, "skipped", now)
                counts["skipped"] += 1
                continue
            ready = await _ready(
                sessions, user_id, token, now, require_permission=require_permission
            )
            if ready is None:
                counts["skipped"] += 1
                continue
            language = ready
            try:
                await bot.send_message(
                    chat_id=user_id,
                    text=reminder_text(language, token),
                    reply_markup=reminder_keyboard(token, language),
                )
            except Exception as error:
                await _complete(
                    sessions,
                    user_id,
                    token,
                    "failed",
                    now,
                    blocked=isinstance(error, TelegramForbiddenError),
                )
                logger.warning("Practice reminder delivery failed: user_id=%s", user_id)
                counts["failed"] += 1
            else:
                await _complete(sessions, user_id, token, "sent", now)
                counts["sent"] += 1
        except Exception:
            # One unavailable account must not prevent the rest of the small pilot batch.
            logger.warning("Practice reminder preparation failed: user_id=%s", user_id)
            counts["failed"] += 1
    return counts


async def apply_reminder_action(
    sessions: Sessions,
    user_id: int,
    token: str,
    action: str,
    *,
    now: datetime | None = None,
) -> ReminderSettings | None:
    if action not in ("start", "later", "off"):
        return None
    now = _utc(now or datetime.now(UTC))
    async with sessions.begin() as session:
        row = await _locked_preference(session, user_id, create=False)
        if row is None:
            return None
        delivery = (
            await session.execute(
                select(ReminderDelivery)
                .where(
                    ReminderDelivery.user_id == user_id,
                    ReminderDelivery.token == token,
                    ReminderDelivery.state == "sent",
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or delivery is None:
            return None
        if action in {"start", "later"} and (
            not row.enabled
            or (action == "start" and delivery.last_action is not None)
            or delivery.preference_revision != row.revision
            or delivery.sent_at is None
            or now - _utc(delivery.sent_at) >= timedelta(days=1)
            or token != await _latest_sent(session, user_id)
        ):
            return None
        if action == "later":
            row.snoozed_until = now + timedelta(days=1)
            row.revision += 1
        elif action == "off":
            if not row.enabled:
                return None
            user = await session.get(User, user_id)
            append_permission_event(
                session, user_id, "practice_reminders", "withdraw",
                user.interface_language, "telegram"
            )
            row.enabled = False
            row.revision += 1
        delivery.last_action = action
        if action == "start":
            await record_product_event(session, user_id, "reminder_opened", token, now=now)
        return _settings(row)


async def reminder_language(sessions: Sessions, user_id: int) -> str:
    async with sessions.begin() as session:
        user = await session.get(User, user_id)
        return (
            user.interface_language
            if user is not None and user.interface_language in {"ru", "uk", "en"}
            else "ru"
        )

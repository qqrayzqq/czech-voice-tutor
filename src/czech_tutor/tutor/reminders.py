"""Bounded, opt-in practice reminders without model calls or open network transactions."""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, time, timedelta
from secrets import token_hex
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence.models import Conversation, Message, User
from czech_tutor.persistence.models.practice import PracticePreference
from czech_tutor.persistence.models.reminder import ReminderDelivery, ReminderPreference
from czech_tutor.tutor.product_events import record_product_event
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
        days=row.days,
        time=row.time,
        timezone=row.timezone,
        snoozed_until=_utc(row.snoozed_until) if row.snoozed_until else None,
    )


async def load_reminders(sessions: Sessions, user_id: int) -> ReminderSettings | None:
    async with sessions.begin() as session:
        if await session.get(User, user_id) is None:
            return None
        return _settings(await session.get(ReminderPreference, user_id))


async def _locked_preference(
    session: AsyncSession, user_id: int, *, create: bool = True,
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
) -> ReminderSettings | None:
    async with sessions.begin() as session:
        row = await _locked_preference(session, user_id)
        if row is None:
            return None
        updates = patch.model_dump(exclude_unset=True)
        merged = ReminderSettings.model_validate(_settings(row).model_dump() | updates)
        for key in updates:
            setattr(row, key, getattr(merged, key))
        if updates:
            row.revision += 1
        if updates.get("enabled") is True:
            row.snoozed_until = None
        return _settings(row)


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
        ("Почати", "Пізніше", "Вимкнути") if language == "uk" else ("Начать", "Позже", "Отключить")
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=label, callback_data=f"remind:{action}:{token}")
                for label, action in zip(labels, ("start", "later", "off"), strict=True)
            ]
        ]
    )


def reminder_text(language: str, goal: str = "general") -> str:
    if language == "uk":
        next_step = {
            "work": "Можна потренувати розмову на роботі.",
            "daily": "Можна потренувати розмову з повсякденного життя.",
            "health": "Можна потренувати розмову з лікарем.",
            "confidence": "Можна спокійно поговорити на знайому тему.",
        }.get(goal, "Можна продовжити розмову або обрати нову тему.")
        return f"Є п’ять хвилин для практики чеської? {next_step}"
    next_step = {
        "work": "Можно потренировать разговор на работе.",
        "daily": "Можно потренировать разговор из повседневной жизни.",
        "health": "Можно потренировать разговор с врачом.",
        "confidence": "Можно спокойно поговорить на знакомую тему.",
    }.get(goal, "Можно продолжить разговор или выбрать новую тему.")
    return f"Есть пять минут для чешского? {next_step}"


async def _claim(sessions: Sessions, user_id: int, now: datetime) -> str | None:
    async with sessions.begin() as session:
        row = await _locked_preference(session, user_id, create=False)
        if row is None or (day := due_local_date(_settings(row), now)) is None:
            return None
        if await _practiced_today(session, user_id, day, row.timezone):
            return None
        token = token_hex(12)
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


async def _ready(
    sessions: Sessions, user_id: int, token: str, now: datetime,
) -> tuple[str, str] | None:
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
                ).with_for_update()
            )
        ).scalar_one_or_none()
        user = await session.get(User, user_id)
        if row is None or delivery is None or user is None:
            return None
        if (
            row.revision != delivery.preference_revision
            or due_local_date(_settings(row), now) != delivery.local_date
            or await _practiced_today(session, user_id, delivery.local_date, row.timezone)
        ):
            delivery.state = "skipped"
            return None
        preference = await session.get(PracticePreference, user_id)
        goal = preference.goal if preference is not None else "general"
        return ("uk" if user.interface_language == "uk" else "ru"), goal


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
                select(ReminderDelivery).where(
                    ReminderDelivery.user_id == user_id,
                    ReminderDelivery.token == token,
                ).with_for_update()
            )
        ).scalar_one_or_none()
        if row is not None:
            row.state = state
            row.sent_at = now if state == "sent" else None
            if state == "sent":
                await record_product_event(session, user_id, "reminder_sent", token, now=now)
        if blocked:
            preference.enabled = False
            preference.revision += 1


async def run_reminders(
    sessions: Sessions,
    bot,
    *,
    is_allowed: AccessCheck,
    usage_guard=None,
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
            ready = await _ready(sessions, user_id, token, now)
            if ready is None:
                counts["skipped"] += 1
                continue
            language, goal = ready
            try:
                await bot.send_message(
                    chat_id=user_id, text=reminder_text(language, goal),
                    reply_markup=reminder_keyboard(token, language)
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
        if action == "start" and delivery.last_action == "start":
            return None
        if action == "later" and delivery.last_action != "later":
            row.snoozed_until = now + timedelta(days=1)
            row.revision += 1
        elif action == "off":
            row.enabled = False
            row.revision += 1
        delivery.last_action = action
        if action == "start":
            await record_product_event(session, user_id, "reminder_opened", token, now=now)
        return _settings(row)


async def reminder_language(sessions: Sessions, user_id: int) -> str:
    async with sessions.begin() as session:
        user = await session.get(User, user_id)
        return "uk" if user is not None and user.interface_language == "uk" else "ru"

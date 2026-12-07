"""Read-only practice regularity, independent of conversation resets and lesson grading."""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import Conversation, Message, User, VoiceJob
from czech_tutor.persistence.models.reminder import ReminderPreference
from czech_tutor.tutor.usage_policy import MAX_VOICE_SECONDS


class ActivityDay(BaseModel):
    date: date
    replies: int = Field(ge=0)
    voice_seconds: int = Field(ge=0)


class PracticeActivity(BaseModel):
    timezone: str
    today: date
    streak_days: int = Field(ge=0)
    state: Literal['active', 'available', 'broken', 'new']
    days: list[ActivityDay] = Field(min_length=7, max_length=7)


async def load_activity(
    session: AsyncSession, user_id: int, *, now: datetime | None = None,
) -> PracticeActivity | None:
    if await session.get(User, user_id) is None:
        return None
    preference = await session.get(ReminderPreference, user_id)
    timezone = preference.timezone if preference is not None else 'Europe/Prague'
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        timezone, zone = 'Europe/Prague', ZoneInfo('Europe/Prague')
    now = now or datetime.now(UTC)
    now = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
    today = now.astimezone(zone).date()
    source = aliased(Message)
    reply = aliased(Message)
    # Only timestamps/durations cross the storage boundary; no dialogue text is loaded.
    rows = (await session.execute(
        select(source.created_at, VoiceJob.duration_seconds)
        .select_from(source)
        .join(Conversation, Conversation.id == source.conversation_id)
        .join(reply, and_(reply.reply_to_message_id == source.id,
                          reply.conversation_id == source.conversation_id))
        .outerjoin(VoiceJob, and_(VoiceJob.source_message_id == source.id,
                                 VoiceJob.telegram_user_id == user_id,
                                 VoiceJob.telegram_chat_id == user_id,
                                 VoiceJob.status == 'confirmed'))
        .where(
            Conversation.telegram_user_id == user_id,
            source.role == 'user', source.telegram_chat_id == user_id,
            source.telegram_message_id > 0, source.generation_status == 'completed',
            source.feedback_status != 'superseded', source.created_at <= now,
            ~func.ltrim(source.text).like('/%'),
            reply.role == 'assistant', reply.telegram_chat_id == user_id,
            reply.telegram_message_id > 0, reply.feedback_status != 'superseded',
        )
    )).all()
    daily: dict[date, list[int]] = defaultdict(lambda: [0, 0])
    for created_at, seconds in rows:
        instant = created_at.replace(tzinfo=UTC) if created_at.tzinfo is None else created_at
        day = instant.astimezone(zone).date()
        daily[day][0] += 1
        daily[day][1] += seconds if seconds is not None and 0 < seconds <= MAX_VOICE_SECONDS else 0
    yesterday = today - timedelta(days=1)
    anchor = today if today in daily else yesterday
    streak = 0
    while anchor in daily:
        streak += 1
        anchor -= timedelta(days=1)
    state = ('active' if today in daily else 'available') if streak else (
        'broken' if daily else 'new'
    )
    monday = today - timedelta(days=today.weekday())
    return PracticeActivity(
        timezone=timezone, today=today, streak_days=streak, state=state,
        days=[ActivityDay(date=day, replies=daily.get(day, [0, 0])[0],
                          voice_seconds=daily.get(day, [0, 0])[1])
              for day in (monday + timedelta(days=offset) for offset in range(7))],
    )

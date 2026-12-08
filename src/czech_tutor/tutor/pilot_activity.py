"""Best-effort, content-free pilot facts that never gate lesson delivery."""

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import Conversation, Message
from czech_tutor.tutor.product_events import (
    ClientEventCommand,
    EventName,
    record_client_event,
    record_product_event,
)

logger = logging.getLogger(__name__)
ACTIVITY_TIMEOUT_SECONDS = 1
_QUOTA_REASONS = frozenset({
    'llm_quota', 'asr_quota', 'asr_seconds_quota', 'tts_quota', 'daily_budget', 'monthly_budget',
})


async def best_effort_event(
    sessions, user_id: int, name: EventName, key: str, *, reply_id: int | None = None,
) -> None:
    try:
        async with asyncio.timeout(ACTIVITY_TIMEOUT_SECONDS):
            async with sessions.begin() as session:
                await record_product_event(session, user_id, name, key, reply_id=reply_id)
    except Exception:
        logger.warning('Failed to record pilot activity')


async def best_effort_client_event(
    sessions, user_id: int, command: ClientEventCommand,
) -> None:
    """Use the shared owned-context and calendar-day rules after successful interactions."""
    try:
        async with asyncio.timeout(ACTIVITY_TIMEOUT_SECONDS):
            async with sessions.begin() as session:
                await record_client_event(session, user_id, command)
    except Exception:
        logger.warning("Failed to record pilot client activity")


async def track_quota_limit(
    sessions, user_id: int, reason: str, *, now: datetime | None = None,
) -> None:
    if reason not in _QUOTA_REASONS:
        return
    now = now or datetime.now(UTC)
    now = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
    await best_effort_event(
        sessions, user_id, 'quota_reached', f'quota:{reason}:{now.date().isoformat()}',
    )


async def track_reply_delivery(sessions, reply_id: int) -> None:
    source = aliased(Message)
    statement = (
        select(Conversation.telegram_user_id, source.id, source.telegram_message_id)
        .select_from(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(source, source.id == Message.reply_to_message_id)
        .where(
            Message.id == reply_id,
            Message.role == 'assistant',
            Message.telegram_message_id.is_not(None),
            Message.telegram_chat_id == Conversation.telegram_user_id,
            source.role == 'user',
            source.conversation_id == Message.conversation_id,
            source.telegram_chat_id == Conversation.telegram_user_id,
            source.generation_status == 'completed',
        )
    )
    try:
        async with asyncio.timeout(ACTIVITY_TIMEOUT_SECONDS):
            async with sessions.begin() as session:
                row = (await session.execute(statement)).one_or_none()
                if row is None:
                    return
                user_id, source_id, telegram_message_id = row
                await record_product_event(
                    session, user_id, 'reply_delivered', f'reply:{reply_id}', reply_id=reply_id,
                )
                if telegram_message_id is not None and telegram_message_id < 0:
                    await record_product_event(
                        session, user_id, 'practice_started', f'source:{source_id}',
                        reply_id=reply_id,
                    )
    except Exception:
        logger.warning('Failed to record delivered practice activity')

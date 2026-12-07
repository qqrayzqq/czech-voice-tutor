"""Explicit practice results and read-only confirmation of an idempotent replay."""

from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import Conversation, Message

PracticeStatus = Literal[
    "started", "already_started", "busy", "limit", "unavailable", "stale", "duplicate",
]


@dataclass(frozen=True)
class PracticeStartOutcome:
    status: PracticeStatus
    retry_available: bool = True


async def has_delivered_practice_reply(session, user_id: int, message_id: int) -> bool:
    """Only a saved delivery for this owner's current history confirms a replay."""
    reply = aliased(Message)
    result = await session.execute(
        select(reply.id)
        .join(Message, reply.reply_to_message_id == Message.id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.telegram_user_id == user_id,
            Message.role == "user",
            Message.telegram_chat_id == user_id,
            Message.telegram_message_id == message_id,
            Message.id > Conversation.history_reset_after_id,
            Message.generation_status == "completed",
            reply.role == "assistant",
            reply.conversation_id == Conversation.id,
            reply.telegram_chat_id == user_id,
            reply.telegram_message_id.is_not(None),
        )
        .limit(1)
    )
    return result.scalar_one_or_none() is not None

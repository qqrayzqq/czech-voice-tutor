"""Bounded recap episodes. Conversation memory and chat activity are independent."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import aliased, load_only

from czech_tutor.persistence.models import Conversation, Message

MAX_PAIRS = 200
RECAP_PAUSE = timedelta(hours=2)


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def delivered_pairs(conversation: Conversation, user_id: int, *, timestamps_only: bool = False):
    reply = aliased(Message)
    statement = select(Message, reply).join(reply, reply.reply_to_message_id == Message.id).where(
        Message.conversation_id == conversation.id,
        reply.conversation_id == conversation.id,
        Message.role == 'user',
        Message.telegram_chat_id == user_id,
        Message.telegram_message_id > 0,
        Message.generation_status == 'completed',
        Message.feedback_status != 'superseded',
        ~func.ltrim(Message.text).like('/%'),
        Message.id > conversation.history_reset_after_id,
        reply.role == 'assistant',
        reply.telegram_chat_id == user_id,
        reply.telegram_message_id > 0,
        reply.feedback_status != 'superseded',
    )
    if timestamps_only:
        statement = statement.options(
            load_only(Message.id, Message.created_at, Message.recap_previous_id,
                      Message.recap_joined),
            load_only(reply.id, reply.created_at),
        )
    return statement


def episode_start(pairs: list[tuple[Message, Message]]) -> int:
    """Index of the first exchange in the latest episode, in chronological order."""
    for index in range(len(pairs) - 1, 0, -1):
        previous, reply = pairs[index - 1]
        current = pairs[index][0]
        if current.recap_joined and current.recap_previous_id == previous.id:
            continue
        if utc(current.created_at) - utc(reply.created_at) >= RECAP_PAUSE:
            return index
    return 0

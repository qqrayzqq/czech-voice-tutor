"""One durable invitation attempt per practice episode, with no paid generation."""

from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import Conversation, Message
from czech_tutor.persistence.models.practice import PracticeFinishRequest, PracticeSession
from czech_tutor.persistence.users import get_user


@dataclass(frozen=True)
class RecapOffer:
    user_id: int
    language: str


def _pairs(conversation: Conversation, user_id: int):
    reply = aliased(Message)
    return select(Message, reply).join(reply, reply.reply_to_message_id == Message.id).where(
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


async def claim_recap_offer(
    session: AsyncSession, user_id: int, chat_id: int, reply_id: int,
) -> RecapOffer | None:
    """The caller commits before Telegram; the learner lock serializes finish/reset."""
    if user_id <= 0 or chat_id != user_id:
        return None
    owner = await get_user(session, user_id, lock=True)
    if owner is None:
        return None
    conversation = (await session.execute(select(Conversation).where(
        Conversation.telegram_user_id == user_id,
    ))).scalar_one_or_none()
    if conversation is None:
        return None
    finished = (await session.execute(select(func.max(PracticeSession.last_source_id)).where(
        PracticeSession.conversation_id == conversation.id,
        PracticeSession.telegram_user_id == user_id,
        PracticeSession.reset_after_id == conversation.history_reset_after_id,
    ))).scalar_one_or_none()
    boundary = max(conversation.history_reset_after_id, finished or 0)
    if conversation.recap_offer_reset_after_id == boundary:
        return None
    pairs = (await session.execute(
        _pairs(conversation, user_id).where(Message.id > boundary)
        .order_by(Message.id.desc()).limit(5)
    )).all()
    if len(pairs) < 5 or pairs[0][1].id != reply_id:
        return None
    latest_input = (await session.execute(select(Message.id).where(
        Message.conversation_id == conversation.id, Message.role == 'user',
        Message.id > conversation.history_reset_after_id,
    ).order_by(Message.id.desc()).limit(1))).scalar_one_or_none()
    if latest_input != pairs[0][0].id:
        return None
    changed = (await session.execute(update(Conversation).where(
        Conversation.id == conversation.id,
        Conversation.history_reset_after_id == conversation.history_reset_after_id,
        Conversation.recap_offer_reset_after_id.is_distinct_from(
            boundary,
        ),
    ).values(recap_offer_reset_after_id=boundary)
      .returning(Conversation.id))).scalar_one_or_none()
    return RecapOffer(user_id, owner.interface_language) if changed is not None else None


async def can_finish_from_message(
    session: AsyncSession, user_id: int, chat_id: int, offer_message_id: int,
) -> bool:
    """Reject an old button after any newer input or reset; /finish stays available."""
    if chat_id != user_id or user_id <= 0 or offer_message_id <= 0:
        return False
    if await get_user(session, user_id, lock=True) is None:
        return False
    conversation = (await session.execute(select(Conversation).where(
        Conversation.telegram_user_id == user_id,
    ))).scalar_one_or_none()
    if conversation is None:
        return False
    latest_input = (await session.execute(select(Message.telegram_message_id).where(
        Message.conversation_id == conversation.id,
        Message.role == 'user',
        Message.telegram_chat_id == user_id,
        Message.id > conversation.history_reset_after_id,
    ).order_by(Message.id.desc()).limit(1))).scalar_one_or_none()
    if latest_input is None or latest_input <= 0 or latest_input >= offer_message_id:
        return False
    pair = (await session.execute(
        _pairs(conversation, user_id).order_by(Message.id.desc()).limit(1),
    )).first()
    return pair is not None and pair[1].telegram_message_id < offer_message_id


async def can_finish_from_reply(
    session: AsyncSession, user_id: int, reply_id: int, *, request_id: str | None = None,
) -> bool:
    """Accept current offers or retries of their already-finished request in this reset."""
    if user_id <= 0 or reply_id <= 0 or await get_user(session, user_id, lock=True) is None:
        return False
    conversation = (await session.execute(select(Conversation).where(
        Conversation.telegram_user_id == user_id,
    ))).scalar_one_or_none()
    if conversation is None:
        return False
    if request_id is not None:
        previous = (await session.execute(select(PracticeSession.id)
            .join(PracticeFinishRequest, PracticeFinishRequest.session_id == PracticeSession.id)
            .join(Message, Message.reply_to_message_id == PracticeSession.last_source_id)
            .where(
                PracticeFinishRequest.telegram_user_id == user_id,
                PracticeFinishRequest.request_id == request_id,
                PracticeSession.telegram_user_id == user_id,
                PracticeSession.conversation_id == conversation.id,
                PracticeSession.reset_after_id == conversation.history_reset_after_id,
                Message.id == reply_id, Message.conversation_id == conversation.id,
                Message.role == 'assistant', Message.telegram_chat_id == user_id,
                Message.telegram_message_id > 0, Message.feedback_status != 'superseded',
            ))).scalar_one_or_none()
        if previous is not None:
            return True
    latest_input = (await session.execute(select(Message.id).where(
        Message.conversation_id == conversation.id, Message.role == 'user',
        Message.id > conversation.history_reset_after_id,
    ).order_by(Message.id.desc()).limit(1))).scalar_one_or_none()
    pair = (await session.execute(
        _pairs(conversation, user_id).order_by(Message.id.desc()).limit(1),
    )).first()
    return pair is not None and pair[0].id == latest_input and pair[1].id == reply_id

"""Local delivery eligibility and explicit copies of saved, undelivered text."""

from dataclasses import dataclass
from typing import Literal

from sqlalchemy import exists, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from czech_tutor.persistence.conversations import get_or_create_conversation
from czech_tutor.persistence.messages import reserve_user_message
from czech_tutor.persistence.models import Conversation, Message, MessageCorrection, User, VoiceJob
from czech_tutor.persistence.users import upsert_user
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.schemas import ReplyToSend


@dataclass(frozen=True)
class TextRecovery:
    status: Literal['ready', 'empty', 'duplicate']
    answer: ReplyToSend | None = None


def _current_reply_query(user_id: int, *, text_only: bool = False):
    source = aliased(Message)
    query = (
        select(Message, User.interface_language)
        .join(source, source.id == Message.reply_to_message_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(User, User.telegram_user_id == Conversation.telegram_user_id)
        .where(
            Conversation.telegram_user_id == user_id,
            Message.role == 'assistant',
            Message.telegram_chat_id.is_(None),
            Message.telegram_message_id.is_(None),
            source.role == 'user',
            source.generation_status == 'completed',
            source.conversation_id == Conversation.id,
            source.telegram_chat_id == user_id,
            source.id > Conversation.history_reset_after_id,
        )
        .order_by(source.id.desc())
    )
    if text_only:
        query = query.where(~exists().where(or_(
            VoiceJob.source_message_id == source.id,
            (VoiceJob.telegram_chat_id == source.telegram_chat_id)
            & (VoiceJob.telegram_message_id == source.telegram_message_id),
        )))
    return query


async def can_deliver_reply(
    session_factory: async_sessionmaker[AsyncSession], user_id: int, reply_id: int,
    *, conversation_id: int | None = None, reset_after_id: int | None = None,
) -> bool:
    """Check immediately before network; no database lock spans a Telegram call."""
    query = _current_reply_query(user_id).where(Message.id == reply_id)
    if conversation_id is not None:
        query = query.where(Conversation.id == conversation_id)
    if reset_after_id is not None:
        query = query.where(Conversation.history_reset_after_id == reset_after_id)
    try:
        async with session_factory.begin() as session:
            return (await session.execute(query)).first() is not None
    except SQLAlchemyError:
        raise StorageError('Failed to check reply delivery eligibility.') from None


async def claim_text_recovery(
    session_factory: async_sessionmaker[AsyncSession], user_id: int, username: str | None,
    chat_id: int, command_message_id: int,
) -> TextRecovery:
    """Consume one explicit command before network, never retry its ambiguous send.

    The caller holds the existing per-user request lease. Another *new* command
    may intentionally request a copy; this is not an automatic resend policy.
    """
    if user_id != chat_id:
        return TextRecovery('empty')
    try:
        async with session_factory.begin() as session:
            learner = await upsert_user(session, user_id, username)
            conversation = await get_or_create_conversation(session, user_id)
            command_id = await reserve_user_message(
                session, conversation.id, chat_id, command_message_id, '/recover',
            )
            if command_id is None:
                return TextRecovery('duplicate')
            await session.execute(update(Message).where(Message.id == command_id).values(
                generation_status='completed', notice_state='skipped',
            ))
            row = (await session.execute(
                _current_reply_query(user_id, text_only=True).limit(1)
            )).first()
            if row is None:
                return TextRecovery('empty')
            reply, _ = row
            kinds = (await session.execute(select(MessageCorrection.kind).where(
                MessageCorrection.message_id == reply.reply_to_message_id,
            ))).scalars().all()
            return TextRecovery('ready', ReplyToSend(
                reply_id=reply.id, reply_cs=reply.text,
                corrections_count=kinds.count('error'), advice_count=kinds.count('advice'),
                has_note=bool(reply.note_ru and reply.note_ru.strip()),
                feedback_status=reply.feedback_status, feedback_language=reply.feedback_language,
                interface_language=learner.interface_language,
            ))
    except SQLAlchemyError:
        raise StorageError('Failed to recover saved text.') from None

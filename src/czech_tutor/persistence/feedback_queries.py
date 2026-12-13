from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import Conversation, Message, MessageCorrection, VoiceJob


async def get_feedback_source(
    session: AsyncSession, reply_id: int, telegram_user_id: int,
) -> tuple[str, bool] | None:
    """Return only the owned input actually assessed for this reply."""
    source = aliased(Message)
    voice = select(VoiceJob.id).where(
        VoiceJob.source_message_id == source.id,
        VoiceJob.telegram_user_id == telegram_user_id,
    ).exists()
    result = await session.execute(
        # Negative Telegram IDs identify server-owned practice starters.
        select(case((source.telegram_message_id < 0, ""), else_=source.text), voice)
        .select_from(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(source, source.id == Message.reply_to_message_id)
        .where(
            Message.id == reply_id,
            Message.role == "assistant",
            Conversation.telegram_user_id == telegram_user_id,
            source.conversation_id == Message.conversation_id,
            source.role == "user",
        )
    )
    row = result.one_or_none()
    return (row[0], bool(row[1])) if row is not None else None


async def get_reply_for_user(
    session: AsyncSession,
    reply_id: int,
    telegram_user_id: int,
) -> Message | None:
    statement = (
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.id == reply_id,
            Message.role == "assistant",
            Conversation.telegram_user_id == telegram_user_id,
        )
    )

    result = await session.execute(statement)
    return result.scalar_one_or_none()


async def get_practice_starter(
    session: AsyncSession, reply_id: int, telegram_user_id: int,
) -> str | None:
    source = aliased(Message)
    result = await session.execute(
        select(source.text)
        .select_from(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(source, source.id == Message.reply_to_message_id)
        .where(
            Message.id == reply_id, Message.role == "assistant",
            Conversation.telegram_user_id == telegram_user_id,
            source.role == "user", source.conversation_id == Message.conversation_id,
            source.telegram_message_id < 0,
        )
    )
    return result.scalar_one_or_none()


async def get_corrections_for_message(
    session: AsyncSession,
    source_message_id: int,
) -> list[MessageCorrection]:
    statement = (
        select(MessageCorrection)
        .where(MessageCorrection.message_id == source_message_id)
        .order_by(MessageCorrection.id.asc())
    )

    result = await session.execute(statement)
    return list(result.scalars().all())


async def get_voice_feedback_evidence(
    session: AsyncSession, reply_id: int, telegram_user_id: int,
) -> tuple[str, str | None, str | None, dict | None, str] | None:
    """Evidence for the same owned, current source; legacy/withdrawn links fail closed."""
    source = aliased(Message)
    result = await session.execute(
        select(source.text, VoiceJob.transcript, VoiceJob.confirmed_text,
               VoiceJob.asr_metadata, VoiceJob.status)
        .select_from(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(source, source.id == Message.reply_to_message_id)
        .join(VoiceJob, VoiceJob.source_message_id == source.id)
        .where(
            Message.id == reply_id, Message.role == 'assistant',
            Conversation.telegram_user_id == telegram_user_id,
            source.conversation_id == Message.conversation_id, source.role == 'user',
            source.id > Conversation.history_reset_after_id,
            source.feedback_status != 'superseded', Message.feedback_status != 'superseded',
            VoiceJob.telegram_user_id == telegram_user_id,
            VoiceJob.telegram_chat_id == telegram_user_id,
            VoiceJob.failure_reason.is_distinct_from('context_reset'),
        )
    )
    row = result.one_or_none()
    return tuple(row) if row is not None else None

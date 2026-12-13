"""Move the model-history boundary without deleting learner records."""

from sqlalchemy import case, exists, or_, update
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.messages import reserve_user_message
from czech_tutor.persistence.models import Conversation, Message, VoiceJob
from czech_tutor.persistence.voice_jobs import ACTIVE_VOICE_JOB_STATUSES


async def reset_history(
    session: AsyncSession, conversation: Conversation, user_id: int, chat_id: int, message_id: int
) -> bool:
    """Reserve the command exactly once while the caller holds the learner lock."""
    marker = await reserve_user_message(session, conversation.id, chat_id, message_id, "/reset")
    if marker is None:
        return False
    await session.execute(
        update(Message)
        .where(Message.id == marker)
        .values(generation_status="completed", notice_state="skipped")
    )
    await session.execute(
        update(Conversation)
        .where(Conversation.id == conversation.id, Conversation.telegram_user_id == user_id)
        .values(
            history_reset_after_id=marker,
            memory=None,
            memory_through_id=0,
            memory_version=Conversation.memory_version + 1,
        )
    )
    delivered = exists().where(
        Message.reply_to_message_id == VoiceJob.source_message_id,
        Message.telegram_message_id.is_not(None),
    )
    await session.execute(
        update(VoiceJob)
        .where(
            VoiceJob.telegram_user_id == user_id,
            or_(
                VoiceJob.status.in_(ACTIVE_VOICE_JOB_STATUSES),
                (VoiceJob.status == "failed") & VoiceJob.failure_reason.in_(
                    ("upload_failed", "asr_error", "usage_limit", "submission_rejected")
                ),
                (VoiceJob.status == "confirmed") & ~delivered,
            ),
        )
        .values(
            status="cancelled",
            failure_reason=case(
                (VoiceJob.failure_reason == "submission_rejected", "unused_file"),
                else_="context_reset",
            ),
            revision=VoiceJob.revision + 1,
            delivery_token=None,
            delivery_lease_until=None,
            card_token=None,
            card_lease_until=None,
        )
        .execution_options(synchronize_session=False)
    )
    return True

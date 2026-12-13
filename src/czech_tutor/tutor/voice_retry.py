"""Owner-scoped, explicit retries. A timeout is not proof of a rejected submission."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.persistence.models import Message, VoiceJob
from czech_tutor.tutor.errors import StorageError

RETRY_AUDIO = ("upload_failed", "submission_rejected", "asr_error", "usage_limit")


@dataclass(frozen=True)
class VoiceRetry:
    job_id: int
    revision: int
    duration: int | None
    has_text: bool
    file_id: str = field(repr=False)


def _eligible(uid: int):
    # A reply saved before a storage/transport error belongs to delivery recovery.
    return select(VoiceJob).where(
        VoiceJob.telegram_user_id == uid,
        VoiceJob.telegram_chat_id == uid,
        VoiceJob.created_at >= datetime.now(UTC) - timedelta(days=1),
        VoiceJob.telegram_file_id != "",
        or_(
            and_(
                VoiceJob.status == "confirmed",
                VoiceJob.failure_reason == "generation_failed",
                VoiceJob.source_message_id.is_not(None),
                VoiceJob.transcript.is_not(None),
                ~exists().where(Message.reply_to_message_id == VoiceJob.source_message_id),
            ),
            and_(
                VoiceJob.status == "failed",
                VoiceJob.failure_reason.in_(RETRY_AUDIO),
                VoiceJob.source_message_id.is_(None),
                VoiceJob.transcript.is_(None),
            ),
        ),
    )


async def retry_choices(factory, uid, *, message_id=None, job_id=None):
    query = _eligible(uid)
    if message_id is not None:
        query = query.where(VoiceJob.telegram_message_id == message_id)
    if job_id is not None:
        query = query.where(VoiceJob.id == job_id)
    try:
        async with factory.begin() as session:
            rows = await session.execute(query.order_by(VoiceJob.id.desc()).limit(3))
            return [
                VoiceRetry(
                    row.id,
                    row.revision,
                    row.duration_seconds,
                    row.status == "confirmed",
                    row.telegram_file_id,
                )
                for row in rows.scalars()
            ]
    except SQLAlchemyError:
        raise StorageError("Failed to read voice retry options.") from None


async def lock_retry(session, uid, choice):
    result = await session.execute(
        _eligible(uid)
        .where(
            VoiceJob.id == choice.job_id,
            VoiceJob.revision == choice.revision,
            VoiceJob.telegram_file_id == choice.file_id,
        )
        .with_for_update()
    )
    return result.scalar_one_or_none()

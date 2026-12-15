"""Transaction-local access operations; the caller owns commit boundaries."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.card_audio import erase_personal_audio
from czech_tutor.persistence.models import User
from czech_tutor.persistence.models.access import AccessMutex, AccessRequest


def aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def lock_admissions(session: AsyncSession) -> None:
    # The UPSERT acquires a write lock even on SQLite, FOR UPDATE serializes PostgreSQL.
    await session.execute(
        insert(AccessMutex)
        .values(id=1)
        .on_conflict_do_update(index_elements=["id"], set_={"id": 1})
    )
    await session.execute(select(AccessMutex.id).where(AccessMutex.id == 1).with_for_update())


async def get_access(session: AsyncSession, user_id: int) -> AccessRequest | None:
    return (
        await session.execute(select(AccessRequest).where(AccessRequest.user_id == user_id))
    ).scalar_one_or_none()


async def admitted_ids(session: AsyncSession) -> set[int]:
    return set(
        (
            await session.execute(
                select(AccessRequest.user_id).where(AccessRequest.admitted_at.is_not(None))
            )
        ).scalars()
    )


async def active_trial_count(
    session: AsyncSession, ids: set[int], now: datetime, pending_ids: set[int]
) -> int:
    if not ids:
        return 0
    # No trial is created by admission. This projection shares the quota table's durable clock.
    from czech_tutor.persistence.models.usage import UsageAccount

    usage = UsageAccount.__table__
    started = dict(
        (
            await session.execute(
                select(usage.c.user_id, usage.c.trial_started_at).where(usage.c.user_id.in_(ids))
            )
        ).all()
    )
    return sum(
        (user_id in pending_ids)
        if started.get(user_id) is None
        else aware(started[user_id]) + timedelta(hours=24) > now
        for user_id in ids
    )


async def approved_ids(session: AsyncSession) -> set[int]:
    return set(
        (
            await session.execute(
                select(AccessRequest.user_id).where(AccessRequest.status == "approved")
            )
        ).scalars()
    )


async def request_rows(session: AsyncSession) -> list[tuple[int, str, str | None]]:
    result = await session.execute(
        select(AccessRequest.user_id, AccessRequest.status, User.username)
        .join(User, User.telegram_user_id == AccessRequest.user_id)
        .order_by(AccessRequest.requested_at, AccessRequest.user_id)
    )
    return [tuple(row) for row in result.all()]


async def erase_history(session: AsyncSession, user_id: int, now: datetime, token: str) -> str:
    """Claim the learner slot and erase only learning content, retaining cleanup handles."""
    from sqlalchemy import delete, or_, update

    from czech_tutor.persistence.models import (
        BetaParticipantNote,
        CompactionJob,
        Conversation,
        Message,
        MessageCorrection,
        ReplyAudio,
        VoiceJob,
    )
    from czech_tutor.persistence.models.access import DeleteConfirmation, DeletedInput
    from czech_tutor.persistence.models.usage import UsageOperation, UsageSlot
    from czech_tutor.persistence.request_leases import release_request_lease
    from czech_tutor.persistence.usage import lock_usage

    # Match UsageGuard transaction order: global usage mutex, then learner row.
    await lock_usage(session)
    now = now.astimezone(UTC)
    claimed = (
        await session.execute(
            update(User)
            .where(
                User.telegram_user_id == user_id,
                or_(User.processing_token.is_(None), User.processing_lease_until <= now),
            )
            .values(processing_token=token, processing_lease_until=now + timedelta(minutes=5))
            .returning(User.telegram_user_id)
        )
    ).scalar_one_or_none()
    if claimed is None:
        return "busy"
    confirmation = (
        await session.execute(
            select(DeleteConfirmation).where(DeleteConfirmation.user_id == user_id)
        )
    ).scalar_one_or_none()
    if confirmation is None or confirmation.token != token or aware(confirmation.expires_at) < now:
        await release_request_lease(session, user_id, token)
        return "expired"
    # Match compaction's parent-before-job order before deleting any child rows.
    await session.execute(
        select(Conversation.id).where(Conversation.telegram_user_id == user_id).with_for_update()
    )
    conversation_ids = select(Conversation.id).where(Conversation.telegram_user_id == user_id)
    message_ids = select(Message.id).where(Message.conversation_id.in_(conversation_ids))
    busy_slot = (
        await session.execute(
            select(UsageSlot.token)
            .where(UsageSlot.user_id == user_id, UsageSlot.expires_at > now)
            .limit(1)
        )
    ).scalar_one_or_none()
    if busy_slot is not None:
        await release_request_lease(session, user_id, token)
        return "busy"
    # State alone does not imply a live worker after cancellation or a process crash.
    # Release only never-submitted reservations; uncertain submitted spend stays reserved.
    await session.execute(
        update(UsageOperation)
        .where(
            UsageOperation.user_id == user_id,
            UsageOperation.state == "reserved",
            UsageOperation.actual_micro.is_(None),
        )
        .values(state="cancelled", actual_micro=0, quota_refunded=True)
    )
    await session.execute(
        update(UsageOperation)
        .where(
            UsageOperation.user_id == user_id,
            UsageOperation.state == "submitted",
            UsageOperation.actual_micro.is_(None),
        )
        .values(state="unknown")
    )
    # Voice inputs also need an erasure marker when no conversation source was created.
    # Cleanup keeps these jobs for external IDs and must not later refund spent ASR quota.
    await session.execute(
        insert(DeletedInput)
        .from_select(
            ["telegram_chat_id", "telegram_message_id"],
            select(VoiceJob.telegram_chat_id, VoiceJob.telegram_message_id).where(
                VoiceJob.telegram_user_id == user_id
            ),
        )
        .on_conflict_do_nothing(index_elements=["telegram_chat_id", "telegram_message_id"])
    )
    await session.execute(
        update(VoiceJob)
        .where(VoiceJob.telegram_user_id == user_id)
        .values(
            transcript=None,
            confirmed_text=None,
            asr_metadata=None,
            telegram_file_id="",
            source_message_id=None,
            status="cancelled",
            card_message_id=None,
            card_token=None,
            card_lease_until=None,
            delivery_token=None,
            delivery_lease_until=None,
        )
    )
    await session.execute(
        insert(DeletedInput)
        .from_select(
            ["telegram_chat_id", "telegram_message_id"],
            select(Message.telegram_chat_id, Message.telegram_message_id).where(
                Message.id.in_(message_ids), Message.role == "user"
            ),
        )
        .on_conflict_do_nothing(index_elements=["telegram_chat_id", "telegram_message_id"])
    )
    await session.execute(
        delete(MessageCorrection).where(MessageCorrection.message_id.in_(message_ids))
    )
    await erase_personal_audio(session, user_id)
    await session.execute(delete(ReplyAudio).where(ReplyAudio.reply_id.in_(message_ids)))
    await session.execute(delete(Message).where(Message.id.in_(message_ids)))
    await session.execute(
        delete(CompactionJob).where(CompactionJob.conversation_id.in_(conversation_ids))
    )
    await session.execute(delete(Conversation).where(Conversation.telegram_user_id == user_id))
    # Owner free-text notes may refer to erased learning content; audit IDs stay content-free.
    await session.execute(delete(BetaParticipantNote).where(BetaParticipantNote.user_id == user_id))
    await session.execute(delete(DeleteConfirmation).where(DeleteConfirmation.user_id == user_id))
    await release_request_lease(session, user_id, token)
    return "deleted"


async def was_deleted_input(session: AsyncSession, chat_id: int, message_id: int) -> bool:
    """Reject delayed Telegram replay without retaining the original learning content."""
    from czech_tutor.persistence.models.access import DeletedInput

    return (
        await session.execute(
            select(DeletedInput.telegram_message_id).where(
                DeletedInput.telegram_chat_id == chat_id,
                DeletedInput.telegram_message_id == message_id,
            )
        )
    ).scalar_one_or_none() is not None

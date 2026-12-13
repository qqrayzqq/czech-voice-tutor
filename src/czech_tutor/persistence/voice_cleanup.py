"""Content-free snapshots and compare-and-clear for independent remote cleanup."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import ceil

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.models import VoiceJob


@dataclass(frozen=True)
class CleanupCandidate:
    id: int
    file_id: str | None
    transcription_id: str | None


async def get_cleanup_batch(
    session: AsyncSession, *, now: datetime, limit: int
) -> list[CleanupCandidate]:
    # Expired workers cannot still be inside the bounded voice request lifecycle.
    # Do not mutate their status, failure reason or usage accounting here.
    eligible = and_(
        or_(
            VoiceJob.status.not_in(("received", "transcribing")),
            VoiceJob.expires_at <= now,
            and_(
                VoiceJob.expires_at.is_(None),
                VoiceJob.created_at < now - timedelta(minutes=15),
            ),
        ),
        or_(
            VoiceJob.soniox_transcription_id.is_not(None),
            and_(
                VoiceJob.soniox_file_id.is_not(None),
                VoiceJob.failure_reason.in_(("unused_file", "submission_rejected")),
            ),
        ),
    )
    count = (
        await session.execute(select(func.count()).select_from(VoiceJob).where(eligible))
    ).scalar_one()
    if not count:
        return []
    # Stable 15-minute buckets match the existing cron. Pending oldest jobs do
    # not permanently starve later pages; changing queues have best-effort fairness.
    bucket = int(now.timestamp()) // 900
    page_count = ceil(count / limit)
    offset = (bucket % page_count) * limit
    rows = await session.execute(
        select(VoiceJob.id, VoiceJob.soniox_file_id, VoiceJob.soniox_transcription_id)
        .where(eligible)
        .order_by(VoiceJob.id)
        .offset(offset)
        .limit(limit)
    )
    candidates = [CleanupCandidate(*row) for row in rows]
    if candidates:
        # A slow first request may consume the entire global budget. Rotate
        # within each page after every full page cycle, including a single page.
        start = (bucket // page_count) % len(candidates)
        candidates = candidates[start:] + candidates[:start]
    return candidates


async def clear_cleanup_handles(session: AsyncSession, candidate: CleanupCandidate) -> bool:
    """Never erase a newer handle saved while vendor calls were in flight."""
    result = await session.execute(
        update(VoiceJob)
        .where(
            VoiceJob.id == candidate.id,
            VoiceJob.soniox_file_id == candidate.file_id,
            VoiceJob.soniox_transcription_id == candidate.transcription_id,
        )
        .values(soniox_file_id=None, soniox_transcription_id=None)
        .returning(VoiceJob.id)
    )
    return result.scalar_one_or_none() is not None

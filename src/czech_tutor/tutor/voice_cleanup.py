"""Bounded, independent retries of persisted Soniox cleanup handles."""

import asyncio
import logging
from datetime import UTC, datetime

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.integrations.soniox import cleanup_transcription
from czech_tutor.persistence.voice_cleanup import clear_cleanup_handles, get_cleanup_batch

logger = logging.getLogger(__name__)


async def run_voice_cleanup(
    session_factory: async_sessionmaker[AsyncSession],
    httpx_client: httpx.AsyncClient,
    api_key: str,
    *,
    limit: int = 20,
    timeout_seconds: float = 5,
    now: datetime | None = None,
) -> dict[str, int]:
    """Retry one rotating page, independently of access or future user activity.

    Remote terminal checks and idempotent DELETEs run outside DB transactions.
    IDs survive partial failures/timeouts for a later invocation. Unknown create
    responses without a transcription ID remain unresolved, never resubmitted.
    `errors` counts DB errors; remote refusals/failures are included in `deferred`.
    External cancellation propagates; no reservations/quotas are released here.
    """
    if not 1 <= limit <= 100 or not 0 < timeout_seconds <= 30:
        raise ValueError("Cleanup requires limit 1..100 and timeout_seconds within (0, 30].")
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("Cleanup now must include a timezone.")
    now = now.astimezone(UTC)
    stats = dict(selected=0, attempted=0, cleaned=0, deferred=0, errors=0, timed_out=0)
    try:
        async with asyncio.timeout(timeout_seconds):
            async with session_factory.begin() as session:
                candidates = await get_cleanup_batch(session, now=now, limit=limit)
            stats["selected"] = len(candidates)
            for candidate in candidates:
                stats["attempted"] += 1
                if not await cleanup_transcription(
                    httpx_client, api_key, candidate.file_id, candidate.transcription_id
                ):
                    stats["deferred"] += 1
                    continue
                async with session_factory.begin() as session:
                    cleared = await clear_cleanup_handles(session, candidate)
                stats["cleaned"] += int(cleared)
                stats["deferred"] += int(not cleared)
    except TimeoutError:
        stats["timed_out"] = 1
    except SQLAlchemyError:
        stats["errors"] += 1
        logger.warning("Failed to record independent Soniox cleanup.")
    return stats

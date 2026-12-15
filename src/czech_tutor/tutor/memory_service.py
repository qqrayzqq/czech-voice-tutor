"""Awaited, best-effort compaction with durable boundaries and conservative billing."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.integrations.compaction import CompactionValidationError, generate_compaction
from czech_tutor.integrations.openai_chat import PayloadLimitError
from czech_tutor.persistence.memory import (
    complete_compaction,
    fail_compaction,
    mark_compaction_submitted,
    reserve_compaction,
)
from czech_tutor.tutor.fact_guard import grounded_memory
from czech_tutor.tutor.metered_generation import generate_metered_reply
from czech_tutor.tutor.usage_policy import UsageLimitError
from czech_tutor.tutor.usage_service import UsageGuard
from czech_tutor.tutor.voice_context import masked_inputs

logger = logging.getLogger(__name__)
CLEANUP_TIMEOUT_SECONDS = 2.0


async def _release_slot(guard: UsageGuard, token: str) -> None:
    """Finish cleanup even if another cancellation arrives while releasing the slot."""
    async def release() -> None:
        async with asyncio.timeout(CLEANUP_TIMEOUT_SECONDS):
            await guard.release_slot(token)

    task = asyncio.create_task(release())
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            break
    try:
        task.result()
    except Exception:
        # The persisted lease still expires if storage is unavailable.
        logger.warning("Failed to release conversation memory slot")
    if cancelled:
        raise asyncio.CancelledError


class MemoryService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        client: httpx.AsyncClient,
        api_key: str,
        guard: UsageGuard,
        has_access: Callable[[int], Awaitable[bool]],
        *,
        timeout_seconds: float = 12.0,
    ):
        if timeout_seconds <= 0:
            raise ValueError("Compaction deadline must be positive")
        self.session_factory = session_factory
        self.client = client
        self.api_key = api_key
        self.guard = guard
        self.has_access = has_access
        self.timeout_seconds = timeout_seconds

    async def compact(self, user_id: int) -> bool:
        token = None
        try:
            async with asyncio.timeout(self.timeout_seconds):
                if not await self.has_access(user_id):
                    return False
                token = await self.guard.acquire_compaction_slot(user_id, f"user:{user_id}")
                if token is None:
                    return False
                async with self.session_factory.begin() as session:
                    work = await reserve_compaction(session, user_id, datetime.now(UTC))
                if work is None:
                    return False
                async with self.session_factory.begin() as session:
                    masked = await masked_inputs(
                        session, user_id, {t.source_id: t.user for t in work.turns},
                    )
                    if not await mark_compaction_submitted(session, work):
                        return False
                # The submitted marker is committed before the provider POST. A
                # uncertain POST outcome never makes this boundary retryable.
                try:
                    memory = await generate_metered_reply(
                        generate_compaction, self.guard, user_id, work.key,
                        self.client, self.api_key, work.previous,
                        [{"source_message_id": turn.source_id,
                          "user_text": masked.get(turn.source_id, turn.user),
                          "assistant_text": turn.assistant} for turn in work.turns],
                        allowed_source_ids=work.allowed_source_ids,
                        usage_purpose="compaction",
                        usage_failure_timeout_seconds=CLEANUP_TIMEOUT_SECONDS,
                    )
                except (UsageLimitError, PayloadLimitError, CompactionValidationError) as error:
                    # Only a denied admission, local rejection or definitively
                    # received invalid response is safe to retry after cooldown.
                    if not isinstance(error, UsageLimitError) or error.reason in {
                        "daily_budget", "monthly_budget"
                    }:
                        async with self.session_factory.begin() as session:
                            await fail_compaction(session, work.key)
                    return False
                memory = grounded_memory(
                    memory, {t.source_id: masked.get(t.source_id, t.user) for t in work.turns},
                )
                async with self.session_factory.begin() as session:
                    return await complete_compaction(session, work, memory.model_dump(mode="json"))
        except asyncio.CancelledError:
            logger.info("Conversation memory compaction cancelled")
            raise
        except Exception:
            logger.warning("Conversation memory compaction failed")
            return False
        finally:
            if token is not None:
                await _release_slot(self.guard, token)

"""Keep a paid response receipt even when its educational JSON is invalid."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from czech_tutor.integrations.openai_chat import PayloadLimitError
from czech_tutor.integrations.usage_receipt import ProviderReceipt
from czech_tutor.tutor.usage_policy import UsageLimitError, UsagePurpose
from czech_tutor.tutor.usage_service import UsageGuard

logger = logging.getLogger(__name__)


class PreflightUsageLimitError(UsageLimitError):
    """A local transport denied admission before any provider request was sent."""


async def _record_failure(
    guard: UsageGuard, key: str, cost: int | None, *, timeout_seconds: float | None = None
) -> None:
    async def persist() -> None:
        if timeout_seconds is None:
            await guard.fail(key, known_cost_micro=cost)
        else:
            async with asyncio.timeout(timeout_seconds):
                await guard.fail(key, known_cost_micro=cost)

    task = asyncio.create_task(persist())
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            continue
        except Exception:
            break
    try:
        task.result()
    except Exception:
        # A durable submitted reservation remains conservative on storage failure.
        logger.warning("Failed to record provider operation failure")


async def generate_metered_reply(
    generator: Callable[..., Awaitable[Any]],
    guard: UsageGuard | None,
    user_id: int,
    key: str,
    *args: Any,
    usage_purpose: UsagePurpose = "reply",
    usage_failure_timeout_seconds: float | None = None,
    **kwargs: Any,
) -> Any:
    if guard is None:
        return await generator(*args, **kwargs)
    if usage_purpose == 'reply':
        await guard.reserve(user_id, key, 'llm')
    else:
        await guard.reserve(user_id, key, 'llm', purpose=usage_purpose)
    if not await guard.submit(key):
        raise UsageLimitError('operation_pending')
    known_cost: int | None = None

    async def receipt(value: ProviderReceipt) -> None:
        nonlocal known_cost
        known_cost = value.actual_micro
        await guard.settle(key, actual_micro=known_cost, external_id=value.external_id)

    try:
        return await generator(*args, **kwargs, on_receipt=receipt)
    except (PayloadLimitError, PreflightUsageLimitError):
        await _record_failure(guard, key, 0, timeout_seconds=usage_failure_timeout_seconds)
        raise
    except BaseException:
        await _record_failure(guard, key, known_cost, timeout_seconds=usage_failure_timeout_seconds)
        raise

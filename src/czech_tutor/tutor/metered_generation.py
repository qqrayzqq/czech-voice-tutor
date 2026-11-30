"""Keep a paid response receipt even when its educational JSON is invalid."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from czech_tutor.integrations.openrouter import PayloadLimitError
from czech_tutor.integrations.usage_receipt import ProviderReceipt
from czech_tutor.tutor.usage_policy import UsageLimitError
from czech_tutor.tutor.usage_service import UsageGuard

logger = logging.getLogger(__name__)


async def _record_failure(guard: UsageGuard, key: str, cost: int | None) -> None:
    task = asyncio.create_task(guard.fail(key, known_cost_micro=cost))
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
    **kwargs: Any,
) -> Any:
    if guard is None:
        return await generator(*args, **kwargs)
    await guard.reserve(user_id, key, 'llm')
    if not await guard.submit(key):
        raise UsageLimitError('operation_pending')
    known_cost: int | None = None

    async def receipt(value: ProviderReceipt) -> None:
        nonlocal known_cost
        known_cost = value.actual_micro
        await guard.settle(key, actual_micro=known_cost, external_id=value.external_id)

    try:
        return await generator(*args, **kwargs, on_receipt=receipt)
    except PayloadLimitError:
        await _record_failure(guard, key, 0)
        raise
    except BaseException:
        await _record_failure(guard, key, known_cost)
        raise

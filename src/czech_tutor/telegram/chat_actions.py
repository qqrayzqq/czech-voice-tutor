"""Best-effort Telegram status updates that never delay reply processing."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from aiogram import Bot


@asynccontextmanager
async def chat_action(
    bot: Bot, chat_id: int, *, action: str = "record_voice", interval: float = 4.5
) -> AsyncIterator[Callable[[], None]]:
    """Yield a nonblocking refresh signal for messages that clear the status."""
    refresh = asyncio.Event()

    async def pulse() -> None:
        while True:
            refresh.clear()
            try:
                await bot.send_chat_action(chat_id=chat_id, action=action)
            except Exception:
                # Cosmetic status failures must not interrupt the actual reply.
                pass
            try:
                async with asyncio.timeout(interval):
                    await refresh.wait()
            except TimeoutError:
                pass

    task = asyncio.create_task(pulse())
    try:
        await asyncio.sleep(0)
        yield refresh.set
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

import asyncio
import logging

import httpx
from aiogram import Bot, Dispatcher
from aiogram.utils.token import TokenValidationError
from dotenv import load_dotenv

from czech_tutor.config import ConfigurationError, Settings
from czech_tutor.persistence.connection import (
    create_database_engine,
    create_session_factory,
)
from czech_tutor.telegram.bootstrap import create_dispatcher


async def _drain_polling_updates(dispatcher: Dispatcher) -> None:
    # aiogram tracks concurrent polling updates separately from its polling loop.
    tasks = tuple(dispatcher._handle_update_tasks)
    if not tasks:
        return
    for task in tasks:
        task.cancel()
    drained = asyncio.gather(*tasks, return_exceptions=True)
    cancelled = False
    while not drained.done():
        try:
            await asyncio.shield(drained)
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError


async def main(settings: Settings) -> None:
    bot = Bot(token=settings.bot_token)
    engine = create_database_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    try:
        async with httpx.AsyncClient() as client:
            dispatcher = create_dispatcher(settings, session_factory, client, bot=bot)
            try:
                await dispatcher.start_polling(
                    bot,
                    handle_as_tasks=settings.memory_enabled,
                    close_bot_session=False,
                    **({"tasks_concurrency_limit": 8} if settings.memory_enabled else {}),
                )
            finally:
                if settings.memory_enabled:
                    await _drain_polling_updates(dispatcher)
    finally:
        try:
            await engine.dispose()
        finally:
            await bot.session.close()


def run() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.WARNING)
    try:
        settings = Settings.from_env()
        asyncio.run(main(settings))
    except ConfigurationError as error:
        raise SystemExit(str(error)) from None
    except TokenValidationError:
        raise SystemExit("Invalid TELEGRAM_BOT_TOKEN format. Check your local .env.") from None


if __name__ == "__main__":
    run()

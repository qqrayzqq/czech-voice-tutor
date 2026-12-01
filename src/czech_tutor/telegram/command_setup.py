"""Register role-specific Telegram menus once after deploying the handlers."""

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.utils.token import TokenValidationError
from dotenv import load_dotenv
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.config import ConfigurationError, Settings
from czech_tutor.persistence.connection import create_database_engine, create_session_factory
from czech_tutor.persistence.users import get_user
from czech_tutor.telegram.menu import configure_commands

logger = logging.getLogger(__name__)


async def setup(settings: Settings) -> int:
    bot = Bot(settings.bot_token)
    engine = create_database_engine(settings.database_url)
    factory = create_session_factory(engine)

    async def language(user_id: int) -> str:
        try:
            async with factory() as session:
                user = await get_user(session, user_id)
                return (user.interface_language or "ru") if user is not None else "ru"
        except SQLAlchemyError:
            logger.warning("Failed to load command menu language: telegram_user_id=%s", user_id)
            return "ru"

    try:
        async with asyncio.timeout(30):
            return await configure_commands(bot, settings, language)
    finally:
        try:
            await engine.dispose()
        finally:
            await bot.session.close()


def run() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.WARNING)
    try:
        failed = asyncio.run(setup(Settings.from_env()))
    except (
        ConfigurationError, TokenValidationError, TelegramAPIError, SQLAlchemyError, TimeoutError,
    ):
        raise SystemExit("Failed to configure Telegram command menus.") from None
    if failed:
        raise SystemExit(f"Private chat menus not updated: {failed}. Retry /start in those chats.")
    print("Telegram command menus configured. No messages or AI requests were sent.")


if __name__ == "__main__":
    run()

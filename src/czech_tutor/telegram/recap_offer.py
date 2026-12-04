"""Best-effort chat invitation; durable attempt and network never share a transaction."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from czech_tutor.tutor.recap_offer import claim_recap_offer

logger = logging.getLogger(__name__)


def recap_offer_text(language: str) -> str:
    return ('Хочеш короткий підсумок і вправу за цією розмовою?' if language == 'uk' else
            'Хочешь короткий итог и упражнение по этому разговору?')


def recap_offer_keyboard(language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text='Підсумок і вправа' if language == 'uk' else 'Итог и упражнение',
        callback_data='practice:finish',
    )]])


async def send_recap_offer(
    sessions, bot, chat_id: int, reply_id: int, *,
    is_allowed: Callable[[int], Awaitable[bool]],
) -> None:
    if bot is None or chat_id <= 0:
        return
    try:
        async with asyncio.timeout(5):
            if not await is_allowed(chat_id):
                return
            async with asyncio.timeout(1):
                async with sessions.begin() as session:
                    offer = await claim_recap_offer(session, chat_id, chat_id, reply_id)
            if offer is None:
                return
            await bot.send_message(
                offer.user_id, recap_offer_text(offer.language), parse_mode=None,
                reply_markup=recap_offer_keyboard(offer.language),
            )
    except Exception:
        logger.warning('Failed to send optional recap invitation')

"""Best-effort chat invitation; durable attempt and network never share a transaction."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from urllib.parse import urlencode
from uuid import NAMESPACE_URL, uuid5

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from czech_tutor.telegram.menu import mini_app_page
from czech_tutor.tutor.recap_offer import claim_recap_offer

logger = logging.getLogger(__name__)


def recap_offer_text(language: str) -> str:
    if language == "en":
        return "Would you like a short recap and an exercise based on this conversation?"
    return (
        "Хочеш короткий підсумок і вправу за цією розмовою?"
        if language == "uk"
        else "Хочешь короткий итог и упражнение по этому разговору?"
    )


def recap_offer_keyboard(
    language: str,
    mini_app_url: str | None = None,
    reply_id: int | None = None,
) -> InlineKeyboardMarkup:
    action = {"callback_data": "practice:finish"}
    if mini_app_url and reply_id is not None:
        params = {
            "view": "practice",
            "lang": language if language in {"ru", "uk", "en"} else "ru",
            "finish_reply_id": str(reply_id),
            "finish_request_id": str(uuid5(NAMESPACE_URL, f"recap-offer:{reply_id}")),
        }
        action = {
            "web_app": WebAppInfo(
                url=mini_app_page(mini_app_url, "profile.html")
                + "?"
                + urlencode(params)
                + "#practice",
            )
        }
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Recap and exercise"
                    if language == "en"
                    else "Підсумок і вправа"
                    if language == "uk"
                    else "Итог и упражнение",
                    **action,
                )
            ]
        ]
    )


async def send_recap_offer(
    sessions,
    bot,
    chat_id: int,
    reply_id: int,
    *,
    is_allowed: Callable[[int], Awaitable[bool]],
    mini_app_url: str | None = None,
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
                offer.user_id,
                recap_offer_text(offer.language),
                parse_mode=None,
                reply_markup=recap_offer_keyboard(offer.language, mini_app_url, reply_id),
            )
    except Exception:
        logger.warning("Failed to send optional recap invitation")

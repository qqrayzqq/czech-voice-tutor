"""Best-effort chat invitation; durable attempt and network never share a transaction."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from urllib.parse import urlencode
from uuid import NAMESPACE_URL, uuid5

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from czech_tutor.telegram.menu import mini_app_page
from czech_tutor.tutor.recap_offer import ContinuationOffer, claim_recap_offer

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


def _continuation(offer: ContinuationOffer) -> tuple[str, InlineKeyboardMarkup]:
    text, label = {
        "ru": ("После перерыва начат новый итог. Реплик в прошлой части — {count} "
               "({at}). Включить прошлую часть?", "Включить прошлую часть"),
        "uk": ("Після перерви розпочато новий підсумок. Реплік у попередній частині — "
               "{count} ({at}). Додати попередню частину?", "Додати попередню частину"),
        "en": ("A new recap started after the break. Messages in the previous part "
               "— {count} ({at}). Include it?", "Include previous part"),
    }[offer.language]
    button = InlineKeyboardButton(text=label, callback_data=f"practice:join:{offer.source_id}")
    return text.format(count=offer.count, at=offer.ended_at), InlineKeyboardMarkup(
        inline_keyboard=[[button]],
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
            if isinstance(offer, ContinuationOffer):
                text, keyboard = _continuation(offer)
            else:
                text = recap_offer_text(offer.language)
                keyboard = recap_offer_keyboard(offer.language, mini_app_url, reply_id)
            await bot.send_message(offer.user_id, text, parse_mode=None, reply_markup=keyboard)
    except Exception:
        logger.warning("Failed to send optional recap invitation")

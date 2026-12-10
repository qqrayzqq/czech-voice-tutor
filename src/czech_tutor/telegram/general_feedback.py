"""Optional invitations and a single persisted owner notification attempt per feedback."""

import asyncio
import logging
from urllib.parse import urlencode

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from czech_tutor.telegram.access_handlers import PILOT_REVIEWER_ID
from czech_tutor.telegram.menu import mini_app_page
from czech_tutor.tutor.general_feedback import (
    claim_feedback_notification,
    claim_general_feedback_prompt,
)

logger = logging.getLogger(__name__)
_QUOTA_REASONS = frozenset(
    {"llm_quota", "asr_quota", "asr_seconds_quota", "tts_quota", "daily_budget", "monthly_budget"}
)


def feedback_text(language: str) -> str:
    if language == "en":
        return (
            "How was practice? Leave a short review or simply continue. The project "
            "author will read your feedback."
        )
    return (
        "Як пройшла практика? Можна залишити короткий відгук "
        "або просто продовжити. Відгук прочитає автор проєкту."
        if language == "uk"
        else "Как прошла практика? Можно оставить короткий отзыв "
        "или просто продолжить. Отзыв прочитает автор проекта."
    )


def feedback_keyboard(
    mini_app_url: str,
    language: str,
    *,
    include_practice: bool = False,
) -> InlineKeyboardMarkup:
    base = mini_app_page(mini_app_url, "profile.html")
    locale = language if language in {"ru", "uk", "en"} else "ru"
    rows = []
    if include_practice:
        rows.append(
            [
                InlineKeyboardButton(
                    text="Practice recap"
                    if locale == "en"
                    else "Підсумки практики"
                    if locale == "uk"
                    else "Итоги практики",
                    web_app=WebAppInfo(
                        url=base + "?" + urlencode({"view": "practice", "lang": locale})
                    ),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="Leave feedback"
                if locale == "en"
                else "Залишити відгук"
                if locale == "uk"
                else "Оставить отзыв",
                web_app=WebAppInfo(
                    url=base
                    + "?"
                    + urlencode(
                        {
                            "view": "help",
                            "feedback": "1",
                            "lang": locale,
                        }
                    )
                ),
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def claim_optional_feedback(sessions, user_id: int) -> bool:
    """Feedback availability must not roll back a finish or hide a quota notice."""
    try:
        async with asyncio.timeout(1):
            async with sessions.begin() as session:
                claimed = await claim_general_feedback_prompt(session, user_id)
        return claimed
    except Exception:
        logger.warning("Failed to claim general feedback invitation")
        return False


async def claim_quota_feedback(sessions, user_id: int, reason: str) -> bool:
    if reason not in _QUOTA_REASONS:
        return False
    return await claim_optional_feedback(sessions, user_id)


async def notify_general_feedback(sessions, bot, feedback_id: int) -> None:
    """Network is outside the committed claim; lost notifications stay in owner review."""
    if bot is None:
        return
    try:
        async with asyncio.timeout(5):
            async with sessions.begin() as session:
                item = await claim_feedback_notification(session, feedback_id)
            if item is None:
                return
            labels = {"yes": "Хорошо", "partly": "Есть что улучшить", "no": "Не подошло"}
            labels.update({str(stars): f"{stars} из 5" for stars in range(1, 6)})
            await bot.send_message(
                PILOT_REVIEWER_ID,
                f"Отзыв о боте №{item.feedback_id} · участник {item.user_id}\n"
                f"Как прошла практика: {labels[item.value]}\n"
                + (item.comment or "Без комментария"),
                parse_mode=None,
            )
    except Exception:
        logger.warning("Failed to notify pilot reviewer about general feedback")

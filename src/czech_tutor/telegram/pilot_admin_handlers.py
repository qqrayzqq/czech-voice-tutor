"""Read-only pilot inspection for the single designated reviewer in their private chat."""

import logging
from datetime import UTC, datetime, timedelta

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.telegram.access_handlers import PILOT_REVIEWER_ID
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.general_feedback import feedback_for_review
from czech_tutor.tutor.pilot_feedback import reports_for_review
from czech_tutor.tutor.product_events import event_totals

logger = logging.getLogger(__name__)
_EVENT_LABELS = {
    "reply_delivered": "Доставленные ответы",
    "practice_started": "Запуски тем",
    "practice_finished": "Завершения занятий",
    "feedback_opened": "Открытия ответа/разбора",
    "translation_requested": "Обращения к переводу",
    "quota_reached": "Достижения лимита",
    "report_submitted": "Сообщения о проблемах",
    "reminder_sent": "Отправленные напоминания",
    "reminder_opened": "Возвраты из напоминаний",
}
_REPORT_LABELS = {
    "correction": "исправление", "hint": "подсказка", "translation": "перевод",
    "voice": "голос", "interface": "интерфейс",
}


def create_pilot_admin_router(
    session_factory: async_sessionmaker[AsyncSession], *, reviewer_id: int = PILOT_REVIEWER_ID,
    admin_user_ids: frozenset[int] = frozenset(),
) -> Router:
    router = Router(name="pilot_review")
    router.message.filter(F.chat.type == "private", F.from_user.id == reviewer_id,
                          F.chat.id == reviewer_id)

    @router.message(Command("pilot_stats"))
    async def stats(message: Message) -> None:
        now = datetime.now(UTC)
        try:
            async with session_factory.begin() as session:
                totals = await event_totals(session, now-timedelta(days=7), now,
                                           excluded_user_ids=admin_user_ids | {reviewer_id})
        except (SQLAlchemyError, StorageError):
            logger.warning("Failed to load pilot event totals")
            await message.answer("Статистика временно недоступна.", parse_mode=None)
            return
        lines = ["Активность за последние 7 дней (UTC), без администраторов."]
        for name, label in _EVENT_LABELS.items():
            counts = totals.get(name, {"events": 0, "users": 0})
            lines.append(f"{label}: {counts['events']} · участников: {counts['users']}")
        lines.append("\nУчёт начинается с включения этой функции. Счётчики не оценивают знания.")
        await message.answer("\n".join(lines), parse_mode=None)

    @router.message(Command("pilot_reports"))
    async def reports(message: Message) -> None:
        try:
            async with session_factory.begin() as session:
                rows = await reports_for_review(session, limit=10)
        except (SQLAlchemyError, StorageError):
            logger.warning("Failed to load learner reports")
            await message.answer("Обращения временно недоступны.", parse_mode=None)
            return
        lines = ["Последние обращения (до 10):"] if rows else ["Обращений пока нет."]
        for row in rows:
            label = _REPORT_LABELS.get(row.kind, "другое")
            comment = row.comment.strip().replace("\r", "")
            if len(comment) > 200:
                comment = comment[:200] + "…"
            lines.append(f"\n№{row.report_id} · {label} · ответ №{row.reply_id}\n"
                         + (comment or "Без комментария"))
        await message.answer("\n".join(lines), parse_mode=None)

    @router.message(Command("pilot_feedback"))
    async def general_feedback(message: Message) -> None:
        try:
            async with session_factory.begin() as session:
                rows = await feedback_for_review(session, limit=3)
        except (SQLAlchemyError, StorageError):
            logger.warning("Failed to load general feedback")
            await message.answer("Отзывы временно недоступны.", parse_mode=None)
            return
        if not rows:
            await message.answer("Отзывов пока нет.", parse_mode=None)
            return
        labels = {"yes": "Хорошо", "partly": "Есть что улучшить", "no": "Не подошло"}
        labels.update({str(stars): f"{stars} из 5" for stars in range(1, 6)})
        for row in rows:
            comment = row.comment.strip().replace("\r", "")
            await message.answer(
                f"Отзыв о боте №{row.feedback_id} · участник {row.user_id}\n"
                f"Как прошла практика: {labels.get(row.value, row.value)}\n"
                + (comment or "Без комментария"),
                parse_mode=None,
            )

    return router

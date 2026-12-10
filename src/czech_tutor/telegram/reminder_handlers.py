"""Small owner-bound controls on an opt-in practice reminder."""

import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.reminders import (
    apply_reminder_action,
    has_practice_quota,
    reminder_language,
)

logger = logging.getLogger(__name__)


def create_reminder_router(
    session_factory,
    allowed_user_ids: frozenset[int],
    *,
    access_service=None,
    usage_guard=None,
) -> Router:
    router = Router(name="practice_reminders")

    @router.callback_query(F.data.regexp(r"^remind:(start|later|off):[0-9a-f]{24}$"))
    async def reminder_control(event: CallbackQuery) -> None:
        if (
            not isinstance(event.message, Message)
            or event.message.chat.type != "private"
            or event.message.chat.id != event.from_user.id
        ):
            await event.answer()
            return
        user_id = event.from_user.id
        language = "en"
        try:
            allowed = (
                await access_service.is_allowed(user_id)
                if access_service is not None
                else user_id in allowed_user_ids
            )
            if not allowed:
                await event.answer()
                return
            language = await reminder_language(session_factory, user_id)
            action, token = event.data.split(":")[1:]
            if action == "start" and not await has_practice_quota(usage_guard, user_id):
                text = (
                    "Practice is unavailable right now. Check your remaining quota with /usage."
                    if language == "en"
                    else "Практика поки недоступна. Залишок можна перевірити через /usage."
                    if language == "uk"
                    else "Практика пока недоступна. Остаток можно проверить через /usage."
                )
                await event.answer(text)
                return
            result = await apply_reminder_action(session_factory, user_id, token, action)
            if result is None:
                await event.answer()
                return
        except (SQLAlchemyError, StorageError):
            logger.warning("Failed to apply reminder action: user_id=%s", user_id)
            await event.answer(
                "Try again later" if language == "en" else "Спробуй пізніше / Попробуй позже"
            )
            return
        if action == "start":
            await event.answer()
            await event.message.answer(
                (
                    "Write in Czech about what you would like to discuss today. You can "
                    "continue your previous topic."
                )
                if language == "en"
                else (
                    "Напиши чеською, що хочеш сьогодні обговорити. Можна продовжити попередню тему."
                )
                if language == "uk"
                else (
                    "Напиши по-чешски, что хочешь сегодня обсудить. Можно продолжить прошлую тему."
                )
            )
        elif action == "later":
            await event.answer(
                "Paused for a day"
                if language == "en"
                else "Пауза на добу"
                if language == "uk"
                else "Пауза на сутки"
            )
        else:
            await event.answer(
                "Reminders turned off"
                if language == "en"
                else "Нагадування вимкнено"
                if language == "uk"
                else "Напоминания выключены"
            )

    return router

"""Explicit text-only recovery, separate from ordinary paid input routing."""

import logging
from collections.abc import Awaitable, Callable

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from czech_tutor.telegram.keyboards import build_feedback_keyboard
from czech_tutor.telegram.localization import ui
from czech_tutor.telegram.onboarding import telegram_language
from czech_tutor.telegram.request_guard import RequestGuardActions, RequestGuardMiddleware
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.text_delivery import TextRecovery

logger = logging.getLogger(__name__)


def create_recovery_router(
    allowed_user_ids: frozenset[int],
    recover: Callable[[int, str | None, int, int], Awaitable[TextRecovery]],
    confirm_reply_sent: Callable[[int, int, int], Awaitable[None]],
    may_deliver: Callable[[int, int], Awaitable[bool]],
    *,
    request_guard: RequestGuardActions,
    is_allowed: Callable[[int], Awaitable[bool]] | None = None,
    load_language: Callable[[int], Awaitable[str]] | None = None,
    mini_app_url: str | None = None,
) -> Router:
    router = Router(name='saved_text_recovery')

    async def allowed(message: Message) -> bool:
        if message.from_user is None or message.chat.id != message.from_user.id:
            return False
        return (await is_allowed(message.from_user.id) if is_allowed is not None
                else message.from_user.id in allowed_user_ids)

    router.message.filter(F.chat.type == 'private', allowed)
    router.message.middleware(RequestGuardMiddleware(request_guard))

    @router.message(Command('recover'))
    async def recover_text(message: Message) -> None:
        user = message.from_user
        assert user is not None
        if len((message.text or '').split(maxsplit=1)) > 1:
            locale = await load_language(user.id) if load_language else 'ru'
            await message.answer(ui('recover_usage', locale), parse_mode=None)
            return
        try:
            result = await recover(user.id, user.username, message.chat.id, message.message_id)
        except StorageError:
            await message.answer(ui('request_unavailable', telegram_language(user.language_code)),
                                 parse_mode=None)
            return
        if result.status == 'duplicate':
            return
        if result.answer is None:
            locale = await load_language(user.id) if load_language else 'ru'
            await message.answer(ui('recover_empty', locale), parse_mode=None)
            return
        answer = result.answer
        # All database work has committed; check the current owner/reset/access
        # again immediately before this explicitly requested network copy.
        try:
            current = await may_deliver(user.id, answer.reply_id)
        except StorageError:
            await message.answer(ui('request_unavailable', telegram_language(user.language_code)),
                                 parse_mode=None)
            return
        if not current:
            return
        sent = await message.answer(
            ui('recover_copy', answer.interface_language) + '\n\n' + answer.reply_cs,
            parse_mode=None,
            reply_markup=build_feedback_keyboard(
                mini_app_url, answer.reply_id, answer.corrections_count, answer.has_note,
                advice_count=answer.advice_count, language=answer.interface_language,
            ),
        )
        try:
            await confirm_reply_sent(answer.reply_id, sent.chat.id, sent.message_id)
        except StorageError:
            # Never repeat a Telegram send to repair an uncertain database commit.
            logger.warning('Recovered text delivery is unconfirmed: reply_id=%s', answer.reply_id)

    return router

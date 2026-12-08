"""Bound per-user Telegram work across processes using committed database leases."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from aiogram import BaseMiddleware
from aiogram.dispatcher.flags import get_flag
from aiogram.types import CallbackQuery, Message, TelegramObject
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.telegram.general_feedback import feedback_keyboard, feedback_text
from czech_tutor.telegram.localization import ui
from czech_tutor.telegram.onboarding import telegram_language
from czech_tutor.telegram.usage_handlers import limit_keyboard, limit_text
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.practice_outcome import PracticeStartOutcome, PracticeStatus
from czech_tutor.tutor.request_guard import REQUEST_TIMEOUT_SECONDS, RequestClaim
from czech_tutor.tutor.usage_policy import BudgetWarning, UsageLimitError

logger = logging.getLogger(__name__)
BUDGET_WARNING_SECONDS = 3
LIMIT_EVENT_SECONDS = 1
INCIDENT_SECONDS = 0.25


@dataclass(frozen=True)
class RequestGuardActions:
    acquire: Callable[[int, str | None, str], Awaitable[RequestClaim]]
    release: Callable[[int, str], Awaitable[None]]
    budget_warnings: Callable[[], Awaitable[list[BudgetWarning]]] | None = None
    admin_user_ids: frozenset[int] = frozenset()
    after_release: Callable[[int], Awaitable[object]] | None = None
    read_language: Callable[[int, str], Awaitable[str]] | None = None
    on_limit: Callable[[int, str], Awaitable[object]] | None = None
    mini_app_url: str | None = None
    claim_feedback: Callable[[int, str], Awaitable[bool]] | None = None
    on_incident: Callable[[int, str, int | None, str], Awaitable[object]] | None = None

    async def language(self, user_id: int, code: str | None = None) -> str:
        fallback = telegram_language(code)
        return await self.read_language(user_id, fallback) if self.read_language else fallback


async def _notify(event: Message | CallbackQuery, key: str, language: str) -> None:
    try:
        if isinstance(event, CallbackQuery):
            await event.answer(ui(key, language))
        else:
            await event.answer(ui(key, language), parse_mode=None)
    except Exception:
        logger.warning("Failed to send request guard notification")


async def _notify_limit(
    event: Message | CallbackQuery, error: UsageLimitError, language: str,
    mini_app_url: str | None = None, *, general_feedback_requested: bool = False,
):
    if isinstance(event, CallbackQuery):
        try:
            await event.answer()
        except Exception:
            logger.warning('Failed to acknowledge usage limit callback')
        message = event.message
    else:
        message = event
    try:
        if isinstance(message, Message):
            text = limit_text(error, language)
            keyboard = limit_keyboard(error, language, mini_app_url)
            if general_feedback_requested and mini_app_url:
                text += '\n\n' + feedback_text(language)
                keyboard = feedback_keyboard(mini_app_url, language, include_practice=True)
            await message.answer(text, parse_mode=None, reply_markup=keyboard)
    except Exception:
        logger.warning('Failed to send usage limit notification')


async def _claim_limit_feedback(
    actions: RequestGuardActions, event: Message | CallbackQuery, user_id: int, reason: str,
) -> bool:
    message = event.message if isinstance(event, CallbackQuery) else event
    if (actions.claim_feedback is None or not actions.mini_app_url
            or not isinstance(message, Message) or message.chat.type != 'private'
            or message.chat.id != user_id):
        return False
    try:
        async with asyncio.timeout(LIMIT_EVENT_SECONDS):
            return await actions.claim_feedback(user_id, reason)
    except Exception:
        logger.warning('Failed to claim usage limit feedback invitation')
        return False


async def _record_limit(actions: RequestGuardActions, user_id: int, reason: str) -> None:
    if actions.on_limit is None:
        return
    try:
        async with asyncio.timeout(LIMIT_EVENT_SECONDS):
            await actions.on_limit(user_id, reason)
    except Exception:
        logger.warning('Failed to record usage limit event')


async def _record_guard_incident(
    actions: RequestGuardActions, event: Message | CallbackQuery, code: str, request_key: str,
) -> None:
    if actions.on_incident is None or event.from_user is None:
        return
    message = event.message if isinstance(event, CallbackQuery) else event
    if (not isinstance(message, Message) or message.chat.type != "private"
            or message.chat.id != event.from_user.id or message.message_id <= 0):
        return
    try:
        async with asyncio.timeout(INCIDENT_SECONDS):
            await actions.on_incident(
                event.from_user.id, code, message.message_id, request_key,
            )
    except Exception:
        logger.warning("Request incident recording unavailable")


async def _release(actions: RequestGuardActions, user_id: int, token: str) -> bool:
    """Drain the short release even if cancellation is repeated; leave expiry on DB failure."""
    task = asyncio.create_task(actions.release(user_id, token))
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except (StorageError, SQLAlchemyError):
            break
    released = True
    try:
        task.result()
    except (StorageError, SQLAlchemyError):
        # An already delivered reply must never be resent to repair bookkeeping.
        logger.warning("Failed to release request processing lease")
        released = False
    if cancelled:
        raise asyncio.CancelledError
    return released


async def _budget_warnings(actions: RequestGuardActions, event: Message | CallbackQuery):
    if actions.budget_warnings is None or not actions.admin_user_ids:
        return
    try:
        async with asyncio.timeout(BUDGET_WARNING_SECONDS):
            await _send_budget_warnings(actions, event)
    except TimeoutError:
        logger.warning('Pilot budget warning timed out')


async def _send_budget_warnings(actions: RequestGuardActions, event: Message | CallbackQuery):
    try:
        warnings = await actions.budget_warnings()
        for warning in warnings:
            for admin_id in actions.admin_user_ids:
                try:
                    locale = await actions.language(admin_id)
                    text = ui("budget_warning", locale, threshold=warning.threshold,
                              scope=ui(f"budget_{warning.scope}", locale),
                              spent=warning.spent_micro / 1_000_000,
                              limit=warning.limit_micro / 1_000_000)
                    await event.bot.send_message(admin_id,text,parse_mode=None)
                except Exception:
                    logger.warning('Failed to send pilot budget warning')
    except Exception:
        logger.warning('Failed to check pilot budget warnings')


class RequestGuardMiddleware(BaseMiddleware):
    def __init__(
        self, actions: RequestGuardActions, *, timeout_seconds: float = REQUEST_TIMEOUT_SECONDS
    ) -> None:
        self.actions = actions
        self.timeout_seconds = timeout_seconds

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if get_flag(data, "concurrency_exempt", default=False):
            return await handler(event, data)
        if not isinstance(event, (Message, CallbackQuery)):
            return await handler(event, data)
        if event.from_user is None:
            return None
        return await self._run(handler, event, data)

    async def _run(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: Message | CallbackQuery,
        data: dict[str, Any],
    ) -> Any:
        user = event.from_user
        assert user is not None

        def outcome(status: PracticeStatus) -> PracticeStartOutcome | None:
            return (PracticeStartOutcome(status)
                    if data.get("practice_context") is not None else None)

        request_key = (
            f"callback:{event.id}"
            if isinstance(event, CallbackQuery)
            else f"message:{event.chat.id}:{event.message_id}"
        )
        try:
            claim = await self.actions.acquire(user.id, user.username, request_key)
        except UsageLimitError as error:
            if error.reason == "concurrency":
                await _record_guard_incident(self.actions, event, "busy", request_key)
            locale = await self.actions.language(user.id, user.language_code)
            feedback_requested = await _claim_limit_feedback(
                self.actions, event, user.id, error.reason,
            )
            await _notify_limit(event, error, locale, self.actions.mini_app_url,
                                general_feedback_requested=feedback_requested)
            await _record_limit(self.actions, user.id, error.reason)
            return outcome("limit")
        except (StorageError, SQLAlchemyError):
            await _record_guard_incident(self.actions, event, "storage_failed", request_key)
            locale = await self.actions.language(user.id, user.language_code)
            await _notify(event, "request_unavailable", locale)
            return outcome("unavailable")
        except TimeoutError:
            await _record_guard_incident(self.actions, event, "timed_out", request_key)
            raise
        if claim.status != "acquired":
            if claim.status == "busy":
                await _record_guard_incident(self.actions, event, "busy", request_key)
                await _notify(event, "request_busy", claim.interface_language)
            elif isinstance(event, CallbackQuery):
                try:
                    await event.answer()
                except Exception:
                    logger.warning("Failed to acknowledge duplicate request")
            return outcome(claim.status)
        assert claim.token is not None
        deadline = asyncio.timeout(self.timeout_seconds)
        try:
            try:
                async with deadline:
                    return await handler(event, data)
            except UsageLimitError as error:
                if error.reason == "concurrency":
                    await _record_guard_incident(self.actions, event, "busy", request_key)
                feedback_requested = await _claim_limit_feedback(
                    self.actions, event, user.id, error.reason,
                )
                await _notify_limit(event, error, claim.interface_language,
                                    self.actions.mini_app_url,
                                    general_feedback_requested=feedback_requested)
                await _record_limit(self.actions, user.id, error.reason)
                return outcome("limit")
            except SQLAlchemyError:
                await _record_guard_incident(self.actions, event, 'storage_failed', request_key)
                logger.warning('Usage storage is unavailable')
                await _notify(event, 'request_unavailable', claim.interface_language)
                return outcome("unavailable")
            except TimeoutError:
                if not deadline.expired():
                    raise
                await _record_guard_incident(self.actions, event, "timed_out", request_key)
                logger.warning("Request processing deadline exceeded")
                await _notify(event, "request_timeout", claim.interface_language)
                return outcome("unavailable")
        finally:
            try:
                released = await _release(self.actions, user.id, claim.token)
                task = asyncio.current_task()
                if (
                    released
                    and not deadline.expired()
                    and (task is None or not task.cancelling())
                    and self.actions.after_release is not None
                ):
                    try:
                        await self.actions.after_release(user.id)
                    except Exception:
                        logger.warning("Conversation memory maintenance failed")
            finally:
                await _budget_warnings(self.actions,event)

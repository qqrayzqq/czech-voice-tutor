"""Optional conversation recaps, generated only after durable finish and notice claims."""

import logging
from collections.abc import Awaitable, Callable
from urllib.parse import urlencode
from uuid import NAMESPACE_URL, uuid5

from aiogram import F, Router
from aiogram.enums import ParseMode
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.telegram.general_feedback import (
    claim_optional_feedback,
    feedback_keyboard,
)
from czech_tutor.telegram.menu import mini_app_page
from czech_tutor.telegram.recap_offer import send_recap_offer
from czech_tutor.tutor.pilot_activity import best_effort_event
from czech_tutor.tutor.practice_progress import (
    claim_finish_notice,
    finish_practice,
    load_resume,
    save_rating,
)
from czech_tutor.tutor.practice_schemas import PracticeSummary
from czech_tutor.tutor.profile_service import ChatPreferences
from czech_tutor.tutor.recap_offer import can_finish_from_message, join_previous_episode

logger = logging.getLogger(__name__)
_COPY = {
    "ru": {
        "notice": "Итоги и упражнение — в разделе «Практика».",
        "open": "Открыть итоги",
        "empty": "Пока нет завершённых обменов для итога. Начни разговор и вернись к /finish.",
        "thanks": "Спасибо за обратную связь!",
        "resume": "Последняя реплика бота: «{excerpt}»\nМожно продолжить с этого места.",
        "resume_question": "Последний вопрос бота: «{excerpt}»\nМожно ответить на него в чате.",
        "resume_hint": "Напиши следующую реплику в чат — контекст разговора сохранён.",
        "missing": "Этот итог уже недоступен.",
        "stale_offer": "Разговор уже изменился. Для нового итога отправь /finish.",
        "unavailable": "Не удалось открыть итоги. Попробуй немного позже.",
    },
    "uk": {
        "notice": "Підсумки та вправа — у розділі «Практика».",
        "open": "Відкрити підсумки",
        "empty": "Ще немає завершених обмінів для підсумку. Почни розмову й повернись до /finish.",
        "thanks": "Дякуємо за зворотний зв’язок!",
        "resume": "Остання репліка бота: «{excerpt}»\nМожна продовжити з цього місця.",
        "resume_question": "Останнє запитання бота: «{excerpt}»\nМожна відповісти на нього в чаті.",
        "resume_hint": "Напиши наступну репліку в чат — контекст розмови збережено.",
        "missing": "Цей підсумок уже недоступний.",
        "stale_offer": "Розмова вже змінилася. Для нового підсумку надішли /finish.",
        "unavailable": "Не вдалося відкрити підсумки. Спробуй трохи пізніше.",
    },
}

_COPY["en"] = {
    "notice": "Your recap and exercise are in Practice.",
    "open": "Open recap",
    "empty": "There are no completed exchanges yet. Start a conversation and return to /finish.",
    "thanks": "Thank you for your feedback!",
    "resume": "Latest tutor reply: “{excerpt}”\nYou can continue from here.",
    "resume_question": "Latest tutor question: “{excerpt}”\nYou can answer it in the chat.",
    "resume_hint": "Write your next message in the chat — the conversation context is saved.",
    "missing": "This recap is no longer available.",
    "stale_offer": "The conversation has changed. Send /finish for a new recap.",
    "unavailable": "I could not open the recap. Please try again later.",
}


def summary_text(summary: PracticeSummary, language: str) -> str:
    copy = _COPY.get(language, _COPY["ru"])
    if not summary.exchange_count:
        return copy["unavailable"] if summary.recap_status == "unavailable" else copy["empty"]
    return copy["notice"]


def _keyboard(
    summary: PracticeSummary,
    language: str,
    mini_app_url: str,
) -> InlineKeyboardMarkup:
    copy = _COPY.get(language, _COPY["ru"])
    params = {"view": "practice", "lang": language if language in {"ru", "uk", "en"} else "ru"}
    if summary.session_id is not None:
        params["session_id"] = str(summary.session_id)
    rows = [
        [
            InlineKeyboardButton(
                text=copy["open"],
                web_app=WebAppInfo(
                    url=mini_app_page(mini_app_url, "profile.html")
                    + "?"
                    + urlencode(params)
                    + "#practice",
                ),
            )
        ]
    ]
    if summary.general_feedback_requested:
        rows.extend(feedback_keyboard(mini_app_url, language).inline_keyboard)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def create_practice_router(
    session_factory: async_sessionmaker[AsyncSession],
    allowed_user_ids: frozenset[int],
    *,
    is_allowed: Callable[[int], Awaitable[bool]] | None = None,
    load_language: Callable[[int], Awaitable[str]] | None = None,
    recap_service=None,
    mini_app_url: str | None = None,
) -> Router:
    router = Router(name="practice_progress")
    router.message.filter(F.chat.type == "private")
    router.callback_query.filter(F.message.chat.type == "private")
    preferences = ChatPreferences(session_factory)

    async def language(user_id: int) -> str:
        return (
            await load_language(user_id)
            if load_language
            else await preferences.language(
                user_id,
                "ru",
            )
        )

    async def allowed(event: Message | CallbackQuery) -> bool:
        if event.from_user is None:
            return False
        if isinstance(event, CallbackQuery) and not isinstance(event.message, Message):
            return False
        chat = (
            event.message.chat
            if isinstance(event, CallbackQuery) and event.message
            else (event.chat if isinstance(event, Message) else None)
        )
        if chat is None or chat.id != event.from_user.id:
            return False
        return (
            await is_allowed(event.from_user.id)
            if is_allowed
            else event.from_user.id in allowed_user_ids
        )

    async def finish_message(
        message: Message,
        user_id: int,
        locale: str,
        *,
        send_empty: bool = True,
        check_offer: bool = False,
        acknowledge: Callable[[], Awaitable[None]] | None = None,
    ) -> str | None:
        copy = _COPY.get(locale, _COPY["ru"])
        request_id = str(uuid5(NAMESPACE_URL, f"finish:{message.chat.id}:{message.message_id}"))
        try:
            async with session_factory.begin() as session:
                if check_offer and not await can_finish_from_message(
                    session,
                    user_id,
                    message.chat.id,
                    message.message_id,
                ):
                    return copy["stale_offer"]
                result = await finish_practice(session, user_id, request_id)
                if result.session_id is not None:
                    if not await claim_finish_notice(session, user_id, request_id):
                        return
                result.rating_requested = False
            if result.session_id is not None:
                await best_effort_event(
                    session_factory, user_id, "practice_finished", str(result.session_id)
                )
            if not result.exchange_count and not send_empty:
                return summary_text(result, locale)
            if acknowledge is not None:
                await acknowledge()
            if result.session_id is not None and recap_service is not None:
                try:
                    generated = await recap_service.generate(user_id, result.session_id)
                except Exception:
                    logger.warning("Failed to generate native practice recap")
                    result = result.model_copy(update={"recap_status": "unavailable"})
                else:
                    result = generated.model_copy(update={"rating_requested": False})
            if result.session_id is not None and result.exchange_count and mini_app_url:
                result.general_feedback_requested = await claim_optional_feedback(
                    session_factory,
                    user_id,
                )
            await message.answer(
                summary_text(result, locale)
                if mini_app_url or not result.exchange_count
                else copy["unavailable"],
                parse_mode=None,
                reply_markup=(
                    _keyboard(result, locale, mini_app_url)
                    if result.exchange_count and mini_app_url
                    else None
                ),
            )
        except SQLAlchemyError:
            logger.warning("Failed to finish practice")
            if not send_empty:
                return copy["unavailable"]
            await message.answer(copy["unavailable"], parse_mode=ParseMode.HTML)
        return None

    @router.message(Command("finish"), allowed)
    async def finish(message: Message) -> None:
        user_id = message.from_user.id
        await finish_message(message, user_id, await language(user_id))

    @router.callback_query(F.data == "practice:finish", allowed)
    async def finish_button(query: CallbackQuery) -> None:
        user_id = query.from_user.id
        acknowledged = False

        async def acknowledge() -> None:
            nonlocal acknowledged
            acknowledged = True
            try:
                await query.answer()
            except Exception:
                logger.warning("Failed to acknowledge practice recap callback")

        note = await finish_message(
            query.message,
            user_id,
            await language(user_id),
            send_empty=False,
            check_offer=True,
            acknowledge=acknowledge,
        )
        if not acknowledged:
            await query.answer(note, show_alert=bool(note))

    @router.callback_query(F.data.regexp(r"^practice:join:[1-9][0-9]{0,18}$"), allowed)
    async def join_part(query: CallbackQuery) -> None:
        user_id = query.from_user.id
        locale = await language(user_id)
        copy = _COPY.get(locale, _COPY["ru"])
        try:
            async with session_factory.begin() as session:
                source_id = int(query.data.rsplit(":", 1)[1])
                reply_id = await join_previous_episode(session, user_id, source_id)
        except SQLAlchemyError:
            await query.answer(copy["unavailable"], show_alert=True)
            return
        if reply_id is None:
            await query.answer(copy["stale_offer"], show_alert=True)
            return
        await query.answer({
            "ru": "Прошлая часть включена в итог.",
            "uk": "Попередню частину додано до підсумку.",
            "en": "Previous part included.",
        }[locale])

        async def still_allowed(owner: int) -> bool:
            return owner == user_id and await allowed(query)

        await send_recap_offer(
            session_factory, query.bot, user_id, reply_id,
            is_allowed=still_allowed, mini_app_url=mini_app_url,
        )

    @router.message(Command("continue", "resume"), allowed)
    async def resume(message: Message) -> None:
        user_id = message.from_user.id
        copy = _COPY.get(await language(user_id), _COPY["ru"])
        try:
            async with session_factory.begin() as session:
                result = await load_resume(session, user_id)
            await message.answer(
                copy["resume_question" if result.question else "resume"].format(
                    excerpt=result.question or result.assistant_excerpt,
                )
                if result.can_resume
                else copy["empty"],
                parse_mode=None,
            )
        except SQLAlchemyError:
            logger.warning("Failed to load practice continuation")
            await message.answer(copy["unavailable"], parse_mode=None)

    @router.callback_query(F.data == "practice:continue", allowed)
    async def continue_hint(query: CallbackQuery) -> None:
        copy = _COPY.get(await language(query.from_user.id), _COPY["ru"])
        await query.answer(copy["resume_hint"], show_alert=True)

    @router.callback_query(
        F.data.regexp(r"^practice:rate:[1-9][0-9]{0,18}:(yes|partly|no)$"), allowed
    )
    async def rate(query: CallbackQuery) -> None:
        user_id = query.from_user.id
        copy = _COPY.get(await language(user_id), _COPY["ru"])
        _, _, session_id, value = query.data.split(":")
        if int(session_id) > 2**63 - 1:
            await query.answer(copy["missing"])
            return
        try:
            async with session_factory.begin() as session:
                found = await save_rating(session, user_id, int(session_id), value, None)
            await query.answer(copy["thanks"] if found else copy["missing"])
        except SQLAlchemyError:
            logger.warning("Failed to save practice rating")
            await query.answer(copy["unavailable"], show_alert=True)

    return router

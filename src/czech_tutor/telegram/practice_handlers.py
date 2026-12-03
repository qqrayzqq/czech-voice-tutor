"""Optional recap commands; no model calls, quota use, or context resets."""

import logging
from collections.abc import Awaitable, Callable
from uuid import NAMESPACE_URL, uuid5

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.tutor.pilot_activity import best_effort_event
from czech_tutor.tutor.practice_progress import (
    claim_finish_notice,
    claim_rating_prompt,
    finish_practice,
    load_resume,
    save_rating,
)
from czech_tutor.tutor.practice_schemas import PracticeSummary
from czech_tutor.tutor.profile_service import ChatPreferences

logger = logging.getLogger(__name__)
_COPY = {
    "ru": {
        "title": "Итоги практики",
        "count": "Обменов репликами: {count}.",
        "reuse": "В более поздней реплике ты использовал исправленное выражение: «{phrase}».",
        "empty": "Пока нет завершённых обменов для итога. Начни разговор и вернись к /finish.",
        "rating": "Удалось потренировать то, что хотелось? Можно не отвечать.",
        "yes": "Да",
        "partly": "Частично",
        "no": "Нет",
        "thanks": "Спасибо за обратную связь!",
        "continue": "Продолжить разговор",
        "resume": "В прошлый раз ты написал: «{excerpt}»\nПродолжай следующей репликой — "
        "контекст разговора сохранён.",
        "resume_hint": "Напиши следующую реплику в чат — контекст разговора сохранён.",
        "missing": "Этот итог уже недоступен.",
        "unavailable": "Не удалось открыть итоги. Попробуй немного позже.",
    },
    "uk": {
        "title": "Підсумки практики",
        "count": "Обмінів репліками: {count}.",
        "reuse": "У пізнішій репліці ти використав виправлений вираз: «{phrase}».",
        "empty": "Ще немає завершених обмінів для підсумку. Почни розмову й повернись до /finish.",
        "rating": "Вдалося потренувати те, що хотілося? Можна не відповідати.",
        "yes": "Так",
        "partly": "Частково",
        "no": "Ні",
        "thanks": "Дякуємо за зворотний зв’язок!",
        "continue": "Продовжити розмову",
        "resume": "Минулого разу ти написав: «{excerpt}»\nПродовжуй наступною реплікою — "
        "контекст розмови збережено.",
        "resume_hint": "Напиши наступну репліку в чат — контекст розмови збережено.",
        "missing": "Цей підсумок уже недоступний.",
        "unavailable": "Не вдалося відкрити підсумки. Спробуй трохи пізніше.",
    },
}


def summary_text(summary: PracticeSummary, language: str) -> str:
    copy = _COPY.get(language, _COPY["ru"])
    if not summary.exchange_count:
        return copy["empty"]
    lines = [copy["title"], copy["count"].format(count=summary.exchange_count)]
    lines.extend(copy["reuse"].format(phrase=item.phrase) for item in summary.repeated_phrases)
    return "\n".join(lines)


def _keyboard(summary: PracticeSummary, language: str) -> InlineKeyboardMarkup:
    copy = _COPY.get(language, _COPY["ru"])
    rows = [[InlineKeyboardButton(text=copy["continue"], callback_data="practice:continue")]]
    if summary.rating_requested and summary.session_id is not None:
        rows.append(
            [
                InlineKeyboardButton(
                    text=copy[value],
                    callback_data=f"practice:rate:{summary.session_id}:{value}",
                )
                for value in ("yes", "partly", "no")
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def create_practice_router(
    session_factory: async_sessionmaker[AsyncSession],
    allowed_user_ids: frozenset[int],
    *,
    is_allowed: Callable[[int], Awaitable[bool]] | None = None,
    load_language: Callable[[int], Awaitable[str]] | None = None,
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
    ) -> str | None:
        copy = _COPY.get(locale, _COPY["ru"])
        request_id = str(uuid5(NAMESPACE_URL, f"finish:{message.chat.id}:{message.message_id}"))
        try:
            async with session_factory.begin() as session:
                result = await finish_practice(session, user_id, request_id)
                if result.session_id is not None:
                    if not await claim_finish_notice(session, user_id, request_id):
                        return
                    result.rating_requested = await claim_rating_prompt(
                        session,
                        user_id,
                        result.session_id,
                    )
            if result.session_id is not None:
                await best_effort_event(
                    session_factory, user_id, "practice_finished", str(result.session_id)
                )
            text = summary_text(result, locale)
            if not result.exchange_count and not send_empty:
                return text
            if result.rating_requested:
                text += "\n\n" + copy["rating"]
            await message.answer(
                text,
                parse_mode=None,
                reply_markup=_keyboard(result, locale) if result.exchange_count else None,
            )
        except SQLAlchemyError:
            logger.warning("Failed to finish practice")
            if not send_empty:
                return copy["unavailable"]
            await message.answer(copy["unavailable"], parse_mode=None)
        return None

    @router.message(Command("finish"), allowed)
    async def finish(message: Message) -> None:
        user_id = message.from_user.id
        await finish_message(message, user_id, await language(user_id))

    @router.callback_query(F.data == "practice:finish", allowed)
    async def finish_button(query: CallbackQuery) -> None:
        user_id = query.from_user.id
        note = await finish_message(
            query.message, user_id, await language(user_id), send_empty=False
        )
        await query.answer(note, show_alert=bool(note))

    @router.message(Command("continue"), allowed)
    async def resume(message: Message) -> None:
        user_id = message.from_user.id
        copy = _COPY.get(await language(user_id), _COPY["ru"])
        try:
            async with session_factory.begin() as session:
                result = await load_resume(session, user_id)
            await message.answer(
                copy["resume"].format(excerpt=result.excerpt)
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

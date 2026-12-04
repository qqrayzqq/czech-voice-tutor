"""Optional conversation recaps, generated only after durable finish and notice claims."""

import logging
from collections.abc import Awaitable, Callable
from uuid import NAMESPACE_URL, uuid5

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.telegram.general_feedback import (
    claim_optional_feedback,
    feedback_keyboard,
    feedback_text,
)
from czech_tutor.tutor.pilot_activity import best_effort_event
from czech_tutor.tutor.practice_progress import (
    claim_finish_notice,
    finish_practice,
    load_resume,
    save_rating,
)
from czech_tutor.tutor.practice_schemas import PracticeSummary
from czech_tutor.tutor.profile_service import ChatPreferences
from czech_tutor.tutor.recap_offer import can_finish_from_message

logger = logging.getLogger(__name__)
_COPY = {
    "ru": {
        "title": "Итоги практики",
        "partial_title": "Итоги последней части разговора",
        "saved_ru": "Сохранённый итог на русском языке.",
        "saved_uk": "Сохранённый итог на украинском языке.",
        "count": "Обменов репликами: {count}.",
        "topics": "Обсудили",
        "successes": "Получилось",
        "phrases": "Выражения из разговора",
        "points": "На следующую практику",
        "occurrences": "Встречалось в репликах: {count}.",
        "reuse_result": "После исправления «{phrase}» появилось в новой реплике.",
        "used_later": "Позже встретилась верная форма.",
        "progress": "Что получилось в практике",
        "before": "Раньше",
        "after": "В новой реплике",
        "next": "Дальше",
        "short": "Разговор пока короткий: подробные выводы делать рано.",
        "recap_unavailable": "Подробный итог сейчас недоступен. Вот опора для следующей практики.",
        "next_phrase": "Попробуй составить свою фразу с «{phrase}».",
        "next_hint": (
            "Опиши по-чешски одну ситуацию: что произошло, что ты сделал и чем всё закончилось."
        ),
        "reuse": "В более поздней реплике ты использовал исправленное выражение: «{phrase}».",
        "empty": "Пока нет завершённых обменов для итога. Начни разговор и вернись к /finish.",
        "rating": "Удалось потренировать то, что хотелось? Можно не отвечать.",
        "yes": "Да",
        "partly": "Частично",
        "no": "Нет",
        "thanks": "Спасибо за обратную связь!",
        "continue": "Продолжить разговор",
        "resume": "Последняя реплика бота: «{excerpt}»\nМожно продолжить с этого места.",
        "resume_question": "Последний вопрос бота: «{excerpt}»\nМожно ответить на него в чате.",
        "resume_hint": "Напиши следующую реплику в чат — контекст разговора сохранён.",
        "missing": "Этот итог уже недоступен.",
        "stale_offer": "Разговор уже изменился. Для нового итога отправь /finish.",
        "unavailable": "Не удалось открыть итоги. Попробуй немного позже.",
    },
    "uk": {
        "title": "Підсумки практики",
        "partial_title": "Підсумки останньої частини розмови",
        "saved_ru": "Збережений підсумок російською мовою.",
        "saved_uk": "Збережений підсумок українською мовою.",
        "count": "Обмінів репліками: {count}.",
        "topics": "Обговорили",
        "successes": "Вдалося",
        "phrases": "Вирази з розмови",
        "points": "На наступну практику",
        "occurrences": "Траплялося в репліках: {count}.",
        "reuse_result": "Після виправлення «{phrase}» з’явилося в новій репліці.",
        "used_later": "Пізніше трапилася правильна форма.",
        "progress": "Що вдалося у практиці",
        "before": "Раніше",
        "after": "У новій репліці",
        "next": "Далі",
        "short": "Розмова поки коротка: докладні висновки робити рано.",
        "recap_unavailable": (
            "Докладний підсумок зараз недоступний. Ось опора для наступної практики."
        ),
        "next_phrase": "Спробуй скласти свою фразу з «{phrase}».",
        "next_hint": "Опиши чеською одну ситуацію: що сталося, що ти зробив і чим усе закінчилося.",
        "reuse": "У пізнішій репліці ти використав виправлений вираз: «{phrase}».",
        "empty": "Ще немає завершених обмінів для підсумку. Почни розмову й повернись до /finish.",
        "rating": "Вдалося потренувати те, що хотілося? Можна не відповідати.",
        "yes": "Так",
        "partly": "Частково",
        "no": "Ні",
        "thanks": "Дякуємо за зворотний зв’язок!",
        "continue": "Продовжити розмову",
        "resume": "Остання репліка бота: «{excerpt}»\nМожна продовжити з цього місця.",
        "resume_question": "Останнє запитання бота: «{excerpt}»\nМожна відповісти на нього в чаті.",
        "resume_hint": "Напиши наступну репліку в чат — контекст розмови збережено.",
        "missing": "Цей підсумок уже недоступний.",
        "stale_offer": "Розмова вже змінилася. Для нового підсумку надішли /finish.",
        "unavailable": "Не вдалося відкрити підсумки. Спробуй трохи пізніше.",
    },
}


def _fragment(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def summary_text(summary: PracticeSummary, language: str) -> str:
    copy = _COPY.get(language, _COPY["ru"])
    if not summary.exchange_count:
        return copy["unavailable"] if summary.recap_status == "unavailable" else copy["empty"]
    sections = [copy["partial_title"] if summary.recap_partial else copy["title"]]
    participation = [item for item in summary.progress_observations if item.kind == "participation"]
    if participation:
        sections.append(_fragment(participation[0].text, 160))
    reuse = [item for item in summary.progress_observations if item.kind == "reuse"]
    ready = summary.recap_status == "ready"
    if ready:
        if summary.recap_language in {"ru", "uk"} and summary.recap_language != language:
            sections.append(copy[f"saved_{summary.recap_language}"])
        if summary.recap_topics:
            sections.append(copy["topics"] + "\n" + _fragment(summary.recap_topics[0].text, 160))
    else:
        sections.append(copy["short"] if summary.exchange_count < 3 else
                        copy["recap_unavailable"] if summary.recap_status == "unavailable" else
                        copy["count"].format(count=summary.exchange_count))
    if reuse:
        item = reuse[0]
        if summary.review_focus:
            result = copy["reuse_result"].format(phrase=_fragment(item.corrected, 64))
        else:
            result = _fragment(item.text, 160)
            if item.original and item.corrected:
                result += (
                    "\n" + _fragment(item.original, 64) + " → " + _fragment(item.corrected, 64)
                )
        sections.append(copy["successes"] + "\n" + result)
    elif ready and summary.recap_successes:
        sections.append(copy["successes"] + "\n" + _fragment(summary.recap_successes[0].text, 160))
    elif summary.repeated_phrases:
        sections.append(copy["successes"] + "\n" + copy["reuse"].format(
            phrase=_fragment(summary.repeated_phrases[0].phrase, 64),
        ))
    if summary.review_focus:
        sections.append(copy["points"] + "\n" + "\n".join(
            f"• {_fragment(item.original, 64)} → {_fragment(item.corrected, 64)}"
            + "\n" + copy["occurrences"].format(count=item.occurrences)
            + (" " + copy["used_later"] if item.used_later else "")
            + ("\n" + _fragment(item.explanation, 100) if item.explanation else "")
            for item in summary.review_focus[:2]
        ))
    elif not ready and summary.practice_points:
        sections.append(copy["points"] + "\n" + "\n".join(
            f"• {_fragment(item.original, 64)} → {_fragment(item.corrected, 64)}"
            for item in summary.practice_points[:2]
        ))
    next_step = summary.recap_next_step
    if not next_step:
        phrase = (summary.practice_points[0].corrected if summary.practice_points else
                  summary.repeated_phrases[0].phrase if summary.repeated_phrases else "")
        next_step = copy["next_phrase"].format(phrase=_fragment(phrase, 100)) if phrase else (
            copy["next_hint"]
        )
    tail = copy["next"] + "\n" + _fragment(next_step, 240)
    body = "\n\n".join(sections)
    # Leave room for the optional rating question appended by the handler.
    return body[:1120 - len(tail) - 2].rstrip() + "\n\n" + tail


def _keyboard(
    summary: PracticeSummary, language: str, mini_app_url: str | None = None,
) -> InlineKeyboardMarkup:
    copy = _COPY.get(language, _COPY["ru"])
    rows = [[InlineKeyboardButton(text=copy["continue"], callback_data="practice:continue")]]
    if summary.general_feedback_requested and mini_app_url:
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
                    session, user_id, message.chat.id, message.message_id,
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
                    session_factory, user_id,
                )
            text = summary_text(result, locale)
            if result.general_feedback_requested:
                text += "\n\n" + feedback_text(locale)
            await message.answer(
                text,
                parse_mode=None,
                reply_markup=(
                    _keyboard(result, locale, mini_app_url) if result.exchange_count else None
                ),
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
        acknowledged = False

        async def acknowledge() -> None:
            nonlocal acknowledged
            acknowledged = True
            try:
                await query.answer()
            except Exception:
                logger.warning("Failed to acknowledge practice recap callback")

        note = await finish_message(
            query.message, user_id, await language(user_id), send_empty=False, check_offer=True,
            acknowledge=acknowledge,
        )
        if not acknowledged:
            await query.answer(note, show_alert=bool(note))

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

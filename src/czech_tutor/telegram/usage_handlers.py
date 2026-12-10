"""Pilot usage presentation; provider details and money stay out of learner copy."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from czech_tutor.telegram.localization import ui
from czech_tutor.telegram.menu import mini_app_page
from czech_tutor.tutor.usage_policy import UsageLimitError, UsageSnapshot
from czech_tutor.tutor.usage_service import UsageGuard

_COPY = {
    "ru": {
        "llm_quota": "Лимит ответов на этот период исчерпан.",
        "asr_quota": "Лимит входящих голосовых исчерпан. Можно написать текстом.",
        "asr_seconds_quota": "Лимит длительности голосовых исчерпан. Можно написать текстом.",
        "tts_quota": "Лимит озвученных ответов исчерпан. Ответ отправлен текстом.",
        "tts_rate": "Сейчас озвучка занята. Ответ отправлен текстом.",
        "daily_budget": "Общий дневной бюджет пилота исчерпан. Новые занятия приостановлены.",
        "monthly_budget": "Общий месячный бюджет пилота исчерпан. Новые занятия приостановлены.",
        "concurrency": "Сейчас бот занят другими занятиями. Повтори запрос немного позже.",
        "operation_pending": "Этот запрос уже обрабатывался. Повторно запускать его не будем.",
        "unavailable": "Учёт лимитов временно недоступен. Попробуй немного позже.",
        "reset": "Пополнение: {time} по Праге.",
        "trial": "Пробный доступ",
        "daily": "Лимиты на сегодня",
        "admin": "Администратор\nЛичные квоты не применяются. "
        "Расходы входят в общий бюджет пилота.",
        "resources": (
            "Осталось: голосовых — {asr} ({seconds} сек. суммарно), "
            "ответов — {llm}, озвучек — {tts}.\nОдна запись — до 1 мин 30 с."
        ),
        "pending": "Пробные 24 часа начнутся после первого полученного ответа.",
    },
    "uk": {
        "llm_quota": "Ліміт відповідей на цей період вичерпано.",
        "asr_quota": "Ліміт вхідних голосових вичерпано. Можна написати текстом.",
        "asr_seconds_quota": "Ліміт тривалості голосових вичерпано. Можна написати текстом.",
        "tts_quota": "Ліміт озвучених відповідей вичерпано. Відповідь надіслано текстом.",
        "tts_rate": "Зараз озвучка зайнята. Відповідь надіслано текстом.",
        "daily_budget": "Загальний денний бюджет пілота вичерпано. Нові заняття призупинено.",
        "monthly_budget": "Загальний місячний бюджет пілота вичерпано. Нові заняття призупинено.",
        "concurrency": "Зараз бот зайнятий іншими заняттями. Повтори запит трохи пізніше.",
        "operation_pending": "Цей запит уже оброблявся. Повторно його не запускаємо.",
        "unavailable": "Облік лімітів тимчасово недоступний. Спробуй трохи пізніше.",
        "reset": "Поповнення: {time} за Прагою.",
        "trial": "Пробний доступ",
        "daily": "Ліміти на сьогодні",
        "admin": "Адміністратор\nОсобисті квоти не застосовуються. "
        "Витрати входять у загальний бюджет пілота.",
        "resources": (
            "Залишилось: голосових — {asr} ({seconds} с загалом), "
            "відповідей — {llm}, озвучок — {tts}.\nОдин запис — до 1 хв 30 с."
        ),
        "pending": "Пробні 24 години почнуться після першої отриманої відповіді.",
    },
}

_COPY["en"] = {
    "llm_quota": "You have used all replies for this period.",
    "asr_quota": "You have used all incoming voice messages. You can write instead.",
    "asr_seconds_quota": "You have used all voice recording time. You can write instead.",
    "tts_quota": "You have used all spoken replies. The reply was sent as text.",
    "tts_rate": "Speech playback is busy. The reply was sent as text.",
    "daily_budget": "The shared daily pilot budget has been used up. New sessions are paused.",
    "monthly_budget": "The shared monthly pilot budget has been used up. New sessions are paused.",
    "concurrency": "The bot is busy with other sessions. Please try again later.",
    "operation_pending": "This request was already processed. It will not be started again.",
    "unavailable": "Quota tracking is temporarily unavailable. Please try again later.",
    "reset": "Refills: {time}, Prague time.",
    "trial": "Trial access",
    "daily": "Today’s limits",
    "admin": (
        "Administrator\nPersonal quotas do not apply. Usage counts towards the shared pilot budget."
    ),
    "resources": (
        "Remaining: {asr} voice messages ({seconds} seconds total), {llm} replies, "
        "{tts} spoken replies.\nEach recording: up to 1 minute 30 seconds."
    ),
    "pending": "Your 24-hour trial starts after the first delivered reply.",
}


def _time(value: datetime) -> str:
    return value.astimezone(ZoneInfo("Europe/Prague")).strftime("%d.%m %H:%M")


def limit_text(error: UsageLimitError, language: str) -> str:
    copy = _COPY.get(language, _COPY["ru"])
    text = copy.get(error.reason, copy["unavailable"])
    if error.retry_at is not None:
        text += "\n" + copy["reset"].format(time=_time(error.retry_at))
    return text


def limit_keyboard(
    error: UsageLimitError,
    language: str,
    mini_app_url: str | None = None,
) -> InlineKeyboardMarkup | None:
    if error.reason != "llm_quota":
        return None
    ukrainian = language == "uk"
    rows = [
        [
            InlineKeyboardButton(
                text="Practice recap"
                if language == "en"
                else "Підсумки практики"
                if ukrainian
                else "Итоги практики",
                callback_data="practice:finish",
            )
        ]
    ]
    if mini_app_url:
        url = mini_app_page(mini_app_url, "profile.html")
        url += (f"?lang={language}" if language in {"uk", "en"} else "") + "#settings"
        rows.append(
            [
                InlineKeyboardButton(
                    text="Reminders"
                    if language == "en"
                    else "Нагадування"
                    if ukrainian
                    else "Напоминания",
                    web_app=WebAppInfo(url=url),
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def snapshot_text(snapshot: UsageSnapshot, language: str) -> str:
    copy = _COPY.get(language, _COPY["ru"])
    if snapshot.period == "admin":
        return copy["admin"]
    result = (
        copy[snapshot.period]
        + "\n"
        + copy["resources"].format(
            asr=snapshot.asr_remaining,
            seconds=snapshot.asr_seconds_remaining,
            llm=snapshot.llm_remaining,
            tts=snapshot.tts_remaining,
        )
    )
    result += "\n" + (
        copy["reset"].format(time=_time(snapshot.reset_at))
        if snapshot.reset_at
        else copy["pending"]
    )
    return result


def create_usage_router(
    guard: UsageGuard,
    has_access: Callable[[int], Awaitable[bool]],
    load_language: Callable[[int], Awaitable[str]],
    admin_user_ids: frozenset[int],
    *,
    legacy_admin_commands: bool = True,
) -> Router:
    router = Router(name="pilot_usage")
    router.message.filter(F.chat.type == "private")

    async def allowed(message: Message) -> bool:
        return bool(message.from_user and await has_access(message.from_user.id))

    @router.message(Command("usage"), allowed)
    async def usage(message: Message) -> None:
        user_id = message.from_user.id
        await message.answer(
            snapshot_text(await guard.snapshot(user_id), await load_language(user_id)),
            parse_mode=None,
        )

    if legacy_admin_commands:

        @router.message(Command("pilot_budget"), F.from_user.id.in_(admin_user_ids))
        async def budget(message: Message) -> None:
            snap = await guard.snapshot(message.from_user.id)
            await message.answer(
                ui(
                    "budget_balance",
                    await load_language(message.from_user.id),
                    day=snap.daily_budget_remaining_micro / 1_000_000,
                    month=snap.monthly_budget_remaining_micro / 1_000_000,
                ),
                parse_mode=None,
            )

    return router

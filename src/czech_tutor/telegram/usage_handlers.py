"""Pilot usage presentation; provider details and money stay out of learner copy."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

from czech_tutor.tutor.usage_policy import UsageLimitError, UsageSnapshot
from czech_tutor.tutor.usage_service import UsageGuard

_COPY = {
    'ru': {
        'llm_quota': 'Лимит ответов на этот период исчерпан.',
        'asr_quota': 'Лимит входящих голосовых исчерпан. Можно написать текстом.',
        'asr_seconds_quota': 'Лимит длительности голосовых исчерпан. Можно написать текстом.',
        'tts_quota': 'Лимит озвученных ответов исчерпан. Ответ отправлен текстом.',
        'tts_rate': 'Сейчас озвучка занята. Ответ отправлен текстом.',
        'daily_budget': 'Общий дневной бюджет пилота исчерпан. Новые занятия приостановлены.',
        'monthly_budget': 'Общий месячный бюджет пилота исчерпан. Новые занятия приостановлены.',
        'concurrency': 'Сейчас бот занят другими занятиями. Повтори запрос немного позже.',
        'operation_pending': 'Этот запрос уже обрабатывался. Повторно запускать его не будем.',
        'unavailable': 'Учёт лимитов временно недоступен. Попробуй немного позже.',
        'reset': 'Пополнение: {time} по Праге.',
        'trial': 'Пробный доступ', 'daily': 'Лимиты на сегодня',
        'admin': 'Администратор\nЛичные квоты не применяются. '
                 'Расходы входят в общий бюджет пилота.',
        'resources': ('Осталось: голосовых — {asr} (до {seconds} сек.), '
                      'ответов — {llm}, озвучек — {tts}.'),
        'pending': 'Пробные 24 часа начнутся после первого полученного ответа.',
        'intro': 'Это ограниченный пилот. Остаток квот — в профиле; /privacy — данные; '
                 '/delete_history — удалить учебную историю. При общем лимите возможна пауза.',
    },
    'uk': {
        'llm_quota': 'Ліміт відповідей на цей період вичерпано.',
        'asr_quota': 'Ліміт вхідних голосових вичерпано. Можна написати текстом.',
        'asr_seconds_quota': 'Ліміт тривалості голосових вичерпано. Можна написати текстом.',
        'tts_quota': 'Ліміт озвучених відповідей вичерпано. Відповідь надіслано текстом.',
        'tts_rate': 'Зараз озвучка зайнята. Відповідь надіслано текстом.',
        'daily_budget': 'Загальний денний бюджет пілота вичерпано. Нові заняття призупинено.',
        'monthly_budget': 'Загальний місячний бюджет пілота вичерпано. Нові заняття призупинено.',
        'concurrency': 'Зараз бот зайнятий іншими заняттями. Повтори запит трохи пізніше.',
        'operation_pending': 'Цей запит уже оброблявся. Повторно його не запускаємо.',
        'unavailable': 'Облік лімітів тимчасово недоступний. Спробуй трохи пізніше.',
        'reset': 'Поповнення: {time} за Прагою.',
        'trial': 'Пробний доступ', 'daily': 'Ліміти на сьогодні',
        'admin': 'Адміністратор\nОсобисті квоти не застосовуються. '
                 'Витрати входять у загальний бюджет пілота.',
        'resources': ('Залишилось: голосових — {asr} (до {seconds} сек.), '
                      'відповідей — {llm}, озвучок — {tts}.'),
        'pending': 'Пробні 24 години почнуться після першої отриманої відповіді.',
        'intro': 'Це обмежений пілот. Залишок квот — у профілі; /privacy — дані; '
                 '/delete_history — видалити навчальну історію. '
                 'За загального ліміту можлива пауза.',
    },
}


def _time(value: datetime) -> str:
    return value.astimezone(ZoneInfo('Europe/Prague')).strftime('%d.%m %H:%M')


def limit_text(error: UsageLimitError, language: str) -> str:
    copy = _COPY.get(language, _COPY['ru'])
    text = copy.get(error.reason, copy['unavailable'])
    if error.retry_at is not None:
        text += '\n' + copy['reset'].format(time=_time(error.retry_at))
    return text


def snapshot_text(snapshot: UsageSnapshot, language: str) -> str:
    copy = _COPY.get(language, _COPY['ru'])
    if snapshot.period == 'admin':
        return copy['admin']
    result = copy[snapshot.period] + '\n' + copy['resources'].format(
        asr=snapshot.asr_remaining, seconds=snapshot.asr_seconds_remaining,
        llm=snapshot.llm_remaining, tts=snapshot.tts_remaining,
    )
    result += '\n' + (copy['reset'].format(time=_time(snapshot.reset_at))
                      if snapshot.reset_at else copy['pending'])
    return result


def pilot_intro(language: str) -> str:
    return _COPY.get(language, _COPY['ru'])['intro']


def create_usage_router(
    guard: UsageGuard,
    has_access: Callable[[int], Awaitable[bool]],
    load_language: Callable[[int], Awaitable[str]],
    admin_user_ids: frozenset[int],
) -> Router:
    router = Router(name='pilot_usage')
    router.message.filter(F.chat.type == 'private')

    async def allowed(message: Message) -> bool:
        return bool(message.from_user and await has_access(message.from_user.id))

    @router.message(Command('usage'), allowed)
    async def usage(message: Message) -> None:
        user_id = message.from_user.id
        await message.answer(snapshot_text(await guard.snapshot(user_id),
                                            await load_language(user_id)), parse_mode=None)

    @router.message(Command('pilot_budget'), F.from_user.id.in_(admin_user_ids))
    async def budget(message: Message) -> None:
        snap = await guard.snapshot(message.from_user.id)
        await message.answer(
            'Остаток общего бюджета с учётом резервов:\n'
            f'День: ${snap.daily_budget_remaining_micro / 1_000_000:.6f}\n'
            f'Месяц: ${snap.monthly_budget_remaining_micro / 1_000_000:.6f}', parse_mode=None,
        )

    return router

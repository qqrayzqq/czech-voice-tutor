"""Private pilot admission and owner-only learning-history removal."""

from collections.abc import Awaitable, Callable

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from czech_tutor.telegram.menu import mini_app_page
from czech_tutor.telegram.onboarding import telegram_language
from czech_tutor.tutor.access_service import AccessService

_COPY = {
    "ru": {
        "pending": (
            "Заявка на пробный доступ отправлена. Ожидай ручного одобрения. /start "
            "покажет статус."
        ),
        "revoked": (
            "Пробный доступ закрыт. /delete_history — удалить учебную историю."
        ),
        "approved": "Доступ одобрен. Отправь /start, чтобы начать.",
        "confirm": (
            "Удалить твою учебную историю, исправления, транскрипции и сохранённое "
            "аудио ответов? Доступ, настройки и квоты сохранятся. Сообщения в Telegram "
            "останутся. Подтверждение действует 10 минут."
        ),
        "button": "Удалить мою историю",
        "deleted": "Учебная история удалена. Профиль доступа и квоты сохранены.",
        "busy": "Сейчас обрабатывается твой запрос. Дождись завершения и повтори подтверждение.",
        "expired": "Подтверждение недействительно или истекло. Отправь /delete_history ещё раз.",
        "empty": "Сохранённой учебной истории пока нет.",
        "forbidden": "Это действие недоступно.",
    },
    "uk": {
        "pending": (
            "Заявку на пробний доступ надіслано. Очікуй ручного схвалення. /start "
            "покаже статус."
        ),
        "revoked": (
            "Пробний доступ закрито. /delete_history — видалити "
            "навчальну історію."
        ),
        "approved": "Доступ схвалено. Надішли /start, щоб почати.",
        "confirm": (
            "Видалити твою навчальну історію, виправлення, транскрипції та збережене "
            "аудіо відповідей? Доступ, налаштування й квоти збережуться. Повідомлення "
            "в Telegram залишаться. Підтвердження діє 10 хвилин."
        ),
        "button": "Видалити мою історію",
        "deleted": "Навчальну історію видалено. Профіль доступу й квоти збережено.",
        "busy": "Зараз обробляється твій запит. Дочекайся завершення та повтори підтвердження.",
        "expired": "Підтвердження недійсне або минув його термін. Надішли /delete_history ще раз.",
        "empty": "Збереженої навчальної історії поки немає.",
        "forbidden": "Ця дія недоступна.",
    },
}
_ADMIN_STATUS = {
    "approved": "Доступ одобрен.",
    "revoked": "Доступ закрыт.",
    "trusted": "Доверенный ID задан в конфигурации; доступ не изменён.",
    "not_found": "Заявка с таким Telegram ID не найдена.",
    "user_capacity": "Лимит участников пилота исчерпан.",
    "trial_capacity": "Все пробные места заняты. Дождись завершения 24 часов пробного доступа.",
    "forbidden": "Это действие недоступно.",
}


_ADMIN_STATUS_UK = {
    "approved": "Доступ схвалено.",
    "revoked": "Доступ закрито.",
    "trusted": "Цей ID задано в конфігурації. Доступ залишився без змін.",
    "not_found": "Заявку з таким Telegram ID не знайдено.",
    "user_capacity": "Усі місця в пілоті зайняті.",
    "trial_capacity": "Усі пробні місця зайняті. Дочекайся завершення пробного періоду.",
    "forbidden": "Ця дія недоступна.",
}


def create_access_router(
    service: AccessService, read_language: Callable[[int, str], Awaitable[str]] | None = None,
    mini_app_url: str | None = None,
) -> Router:
    router = Router(name="pilot_access")
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)

    async def language(event) -> str:
        user = event.from_user
        fallback = telegram_language(user.language_code if user else None)
        return await read_language(user.id, fallback) if read_language and user else fallback

    async def denied(message: Message) -> bool:
        return message.from_user is not None and not await service.is_allowed(message.from_user.id)

    @router.message(CommandStart(), denied)
    async def request(message: Message) -> None:
        status = await service.request(
            message.from_user.id, message.from_user.username,
            language=telegram_language(message.from_user.language_code),
        )
        locale = await language(message)
        text = _COPY[locale][status]
        keyboard = None
        if mini_app_url:
            page = "privacy.uk.html" if locale == "uk" else "privacy.html"
            label = "Дані й контакт" if locale == "uk" else "Данные и контакт"
            button = InlineKeyboardButton(text=label, url=mini_app_page(mini_app_url, page))
            keyboard = InlineKeyboardMarkup(inline_keyboard=[[button]])
        else:
            text += "\nTelegram: @qqrayzqq"
        await message.answer(text, reply_markup=keyboard, parse_mode=None)

    @router.message(Command("delete_history"))
    async def delete_request(message: Message) -> None:
        if message.from_user is None:
            return
        token = await service.make_delete_confirmation(message.from_user.id)
        text = _COPY[await language(message)]
        if token is None:
            await message.answer(text["empty"], parse_mode=None)
            return
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=text["button"],
                        callback_data=f"history_delete:{message.from_user.id}:{token}",
                    )
                ]
            ]
        )
        await message.answer(text["confirm"], reply_markup=keyboard, parse_mode=None)

    @router.callback_query(F.data.startswith("history_delete:"))
    async def delete_confirm(callback: CallbackQuery) -> None:
        parts = callback.data.split(":")
        text = _COPY[await language(callback)]
        if len(parts) != 3 or parts[1] != str(callback.from_user.id):
            await callback.answer(text["forbidden"], show_alert=True)
            return
        status = await service.delete_history(callback.from_user.id, parts[2])
        await callback.answer(text[status], show_alert=True)
        if status != "busy" and isinstance(callback.message, Message):
            await callback.message.edit_text(text[status], reply_markup=None, parse_mode=None)

    @router.message(Command("pilot_requests"))
    async def list_requests(message: Message) -> None:
        if message.from_user is None or message.from_user.id not in service.admin_user_ids:
            await message.answer(_COPY[await language(message)]["forbidden"], parse_mode=None)
            return
        rows = await service.list_requests(message.from_user.id)
        # Numeric identity is authoritative; names are displayed literally, without markup.
        lines = [f"{user_id}: {status}" for user_id, status, _ in rows]
        empty = "Заявок поки немає." if await language(message) == "uk" else "Заявок пока нет."
        for offset in range(0, max(len(lines), 1), 40):
            await message.answer(
                "\n".join(lines[offset : offset + 40]) or empty, parse_mode=None
            )

    @router.message(Command("admit", "revoke"))
    async def admission(message: Message, command: CommandObject) -> None:
        if message.from_user is None or message.from_user.id not in service.admin_user_ids:
            await message.answer(_COPY[await language(message)]["forbidden"], parse_mode=None)
            return
        if (
            command.args is None
            or not command.args.isascii()
            or not command.args.isdigit()
            or not 0 < int(command.args) <= 9223372036854775807
        ):
            prompt = ("Вкажи додатний числовий Telegram ID. Приклад:"
                      if await language(message) == "uk"
                      else "Укажи положительный числовой Telegram ID. Пример:")
            await message.answer(f"{prompt}\n/{command.command} 123456789", parse_mode=None)
            return
        action = service.approve if command.command == "admit" else service.revoke
        status = await action(message.from_user.id, int(command.args))
        statuses = _ADMIN_STATUS_UK if await language(message) == "uk" else _ADMIN_STATUS
        await message.answer(statuses[status], parse_mode=None)

    return router

"""Private pilot admission and owner-only learning-history removal."""

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from czech_tutor.tutor.access_service import AccessService

_COPY = {
    "ru": {
        "pending": (
            "Заявка на пробный доступ отправлена. Ожидай ручного одобрения. /start "
            "покажет статус; /privacy — о данных."
        ),
        "revoked": (
            "Пробный доступ закрыт. /privacy — о данных; /delete_history — удалить учебную историю."
        ),
        "approved": "Доступ одобрен. Отправь /start, чтобы начать.",
        "privacy": (
            "Владелец пилота — @qqrayzqq. Напиши по вопросам о данных или для выхода. "
            "Учебная история остаётся для следующих разговоров до её удаления. "
            "Храним Telegram ID, имя пользователя, настройки, учебные сообщения, "
            "исправления, транскрипции, краткую память разговора и аудио ответов, "
            "а также сведения о доступе и "
            "расходе квот. Голос, текст и ответы передаются Soniox (ASR), "
            "OpenRouter (Amazon Bedrock, LLM), HeyGen (озвучка) для обработки. "
            "/reset очищает краткую память и начинает новый контекст, сохраняя историю. "
            "/delete_history после подтверждения удаляет учебную историю и сохранённое "
            "аудио в боте; профиль доступа и квоты сохраняются. Это не полное удаление "
            "аккаунта: сообщения в Telegram и данные у внешних провайдеров могут "
            "сохраняться; технические ID внешних задач остаются для очистки."
        ),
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
            "покаже статус; /privacy — про дані."
        ),
        "revoked": (
            "Пробний доступ закрито. /privacy — про дані; /delete_history — видалити "
            "навчальну історію."
        ),
        "approved": "Доступ схвалено. Надішли /start, щоб почати.",
        "privacy": (
            "Власник пілоту — @qqrayzqq. Напиши щодо своїх даних або виходу з тесту. "
            "Навчальна історія зберігається для наступних розмов до її видалення. "
            "Зберігаємо Telegram ID, ім’я користувача, налаштування, навчальні "
            "повідомлення, виправлення, транскрипції та аудіо відповідей, а також "
            "коротку пам’ять розмови, відомості про доступ і використання квот. "
            "Голос, текст і відповіді "
            "передаються Soniox (ASR), OpenRouter (Amazon Bedrock, LLM), HeyGen (озвучення) для "
            "обробки. /reset очищає коротку пам’ять і починає новий "
            "контекст, зберігаючи історію. /delete_history після підтвердження видаляє "
            "навчальну історію та збережене аудіо в боті; профіль доступу й квоти "
            "зберігаються. Це не повне видалення облікового запису: повідомлення в "
            "Telegram і дані зовнішніх провайдерів можуть зберігатися; технічні ID "
            "зовнішніх завдань залишаються для очищення."
        ),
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


def create_access_router(service: AccessService) -> Router:
    router = Router(name="pilot_access")
    router.message.filter(F.chat.type == ChatType.PRIVATE)
    router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)

    def copy(event) -> dict[str, str]:
        return _COPY["uk" if event.from_user and event.from_user.language_code == "uk" else "ru"]

    async def denied(message: Message) -> bool:
        return message.from_user is not None and not await service.is_allowed(message.from_user.id)

    @router.message(CommandStart(), denied)
    async def request(message: Message) -> None:
        status = await service.request(message.from_user.id, message.from_user.username)
        await message.answer(copy(message)[status], parse_mode=None)

    @router.message(Command("privacy"))
    async def privacy(message: Message) -> None:
        await message.answer(copy(message)["privacy"], parse_mode=None)

    @router.message(Command("delete_history"))
    async def delete_request(message: Message) -> None:
        if message.from_user is None:
            return
        token = await service.make_delete_confirmation(message.from_user.id)
        text = copy(message)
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
        text = copy(callback)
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
            await message.answer(copy(message)["forbidden"], parse_mode=None)
            return
        rows = await service.list_requests(message.from_user.id)
        # Numeric identity is authoritative; names are displayed literally, without markup.
        lines = [f"{user_id}: {status}" for user_id, status, _ in rows]
        for offset in range(0, max(len(lines), 1), 40):
            await message.answer(
                "\n".join(lines[offset : offset + 40]) or "Заявок пока нет.", parse_mode=None
            )

    @router.message(Command("admit", "revoke"))
    async def admission(message: Message, command: CommandObject) -> None:
        if message.from_user is None or message.from_user.id not in service.admin_user_ids:
            await message.answer(copy(message)["forbidden"], parse_mode=None)
            return
        if (
            command.args is None
            or not command.args.isascii()
            or not command.args.isdigit()
            or not 0 < int(command.args) <= 9223372036854775807
        ):
            prompt = ("Вкажи додатний числовий Telegram ID. Приклад:"
                      if message.from_user.language_code == "uk"
                      else "Укажи положительный числовой Telegram ID. Пример:")
            await message.answer(f"{prompt}\n/{command.command} 123456789", parse_mode=None)
            return
        action = service.approve if command.command == "admit" else service.revoke
        status = await action(message.from_user.id, int(command.args))
        await message.answer(_ADMIN_STATUS[status], parse_mode=None)

    return router

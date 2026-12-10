"""Private pilot admission and owner-only learning-history removal."""

import logging
from collections.abc import Awaitable, Callable

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
    WebAppInfo,
)

from czech_tutor.telegram.localization import ui
from czech_tutor.telegram.menu import mini_app_page
from czech_tutor.telegram.onboarding import LANGUAGES, LEVELS, choice_keyboard, telegram_language
from czech_tutor.tutor.access_service import AccessService

logger = logging.getLogger(__name__)

# Telegram's stable private chat ID for the pilot contact @qqrayzqq.
PILOT_REVIEWER_ID = 685_080_601

_COPY = {
    "ru": {
        "request": "Новая заявка в пилот от {name} (ID {id}).",
        "admit": "Допустить",
        "start_hint": "Чтобы начать, отправь /start или нажми кнопку ниже.",
        "start_button": "Выбрать язык",
        "welcome": (
            "🇨🇿 Доступ к тестированию Czech Voice Tutor открыт!\n\n"
            "Спасибо, что помогаешь мне проверить проект. Здесь можно говорить по-чешски "
            "о своём дне или репетировать разговор, который тебе скоро предстоит. "
            "Если слово вертится на языке, попроси небольшую подсказку.\n\n"
            "После первого разговора буду рад услышать, что тебе помогло и где бот тебя "
            "не понял. Напиши мне в Telegram @qqrayzqq — даже пары слов достаточно."
        ),
        "pending": (
            "Заявка отправлена. Когда администратор откроет доступ, я пришлю "
            "приветствие и выбор уровня. Заново выбрать язык можно через /start."
        ),
        "revoked": ("Пробный доступ закрыт. /delete_history — удалить учебную историю."),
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
        "request": "Нова заявка на участь у пілоті від {name} (ID {id}).",
        "admit": "Надати доступ",
        "start_hint": "Щоб почати, надішли /start або натисни кнопку нижче.",
        "start_button": "Обрати мову",
        "welcome": (
            "🇨🇿 Доступ до тестування Czech Voice Tutor відкрито!\n\n"
            "Дякую, що допомагаєш мені випробувати цей проєкт. Тут можна розповісти "
            "чеською про свій день або потренуватися перед важливою розмовою. Якщо "
            "забудеш слово, попроси підказку й спробуй його пригадати.\n\n"
            "Після першої розмови буду радий почути, що тобі допомогло й де бот тебе "
            "не зрозумів. Напиши мені в Telegram @qqrayzqq — навіть кількох слів вистачить."
        ),
        "pending": (
            "Заявку надіслано. Коли адміністратор відкриє доступ, я надішлю "
            "привітання та вибір рівня. Знову вибрати мову можна через /start."
        ),
        "revoked": ("Пробний доступ закрито. /delete_history — видалити навчальну історію."),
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

_COPY["en"] = {
    "request": "New pilot application from {name} (ID {id}).",
    "admit": "Grant access",
    "start_hint": "Send /start or tap the button below to begin.",
    "start_button": "Choose language",
    "welcome": (
        "🇨🇿 Access to Czech Voice Tutor testing is open!\n\nThank you for helping me "
        "test this project. Talk in Czech about your day or practise an upcoming "
        "conversation. Ask for a small hint if you forget a word.\n\nAfter your first "
        "conversation, I would love to hear what helped and where the bot "
        "misunderstood you. Message me on Telegram @qqrayzqq — even a few words "
        "help."
    ),
    "pending": (
        "Your application has been sent. Once an administrator grants access, I "
        "will send a welcome message and level choices. Use /start to choose your "
        "language again."
    ),
    "revoked": "Trial access is closed. /delete_history — delete your learning history.",
    "approved": "Access approved. Send /start to begin.",
    "confirm": (
        "Delete your learning history, corrections, transcripts and saved reply "
        "audio? Your access, settings and quotas are kept. Telegram messages "
        "remain. Confirmation is valid for 10 minutes."
    ),
    "button": "Delete my history",
    "deleted": "Learning history deleted. Your access profile and quotas are kept.",
    "busy": "Your request is being processed. Wait for it to finish, then confirm again.",
    "expired": "Confirmation is invalid or expired. Send /delete_history again.",
    "empty": "There is no saved learning history yet.",
    "forbidden": "This action is unavailable.",
}
_ADMIN_STATUS = {
    "approved": "Доступ одобрен.",
    "already_approved": "Эта заявка уже одобрена.",
    "notice_failed": "Доступ открыт. Уведомление не доставлено. Участник может нажать /start.",
    "revoked": "Доступ закрыт.",
    "trusted": "Доверенный ID задан в конфигурации; доступ не изменён.",
    "not_found": "Заявка с таким Telegram ID не найдена.",
    "user_capacity": "Лимит участников пилота исчерпан.",
    "trial_capacity": "Все пробные места заняты. Дождись завершения 24 часов пробного доступа.",
    "forbidden": "Это действие недоступно.",
}


_ADMIN_STATUS_UK = {
    "approved": "Доступ схвалено.",
    "already_approved": "Цю заявку вже схвалено.",
    "notice_failed": "Доступ відкрито. Сповіщення не доставлено. Учасник може натиснути /start.",
    "revoked": "Доступ закрито.",
    "trusted": "Цей ID задано в конфігурації. Доступ залишився без змін.",
    "not_found": "Заявку з таким Telegram ID не знайдено.",
    "user_capacity": "Усі місця в пілоті зайняті.",
    "trial_capacity": "Усі пробні місця зайняті. Дочекайся завершення пробного періоду.",
    "forbidden": "Ця дія недоступна.",
}


def admit_button(user_id: int, label: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=label, callback_data=f"pilot_admit:{user_id}")


def parse_user_id(value: str | None) -> int | None:
    if not value or len(value) > 19 or not value.isascii() or not value.isdigit():
        return None
    number = int(value)
    return number if 0 < number < 2**63 else None


async def send_approval_notice(bot: Bot, target: int, language: str = "ru") -> None:
    """Send the committed admission notice once; caller records an unknown receipt on failure."""
    locale = language if language in {"ru", "uk", "en"} else "ru"
    await bot.send_message(
        target,
        _COPY[locale]["welcome"] + "\n\n" + ui("setup_level", locale),
        reply_markup=choice_keyboard(LEVELS, 3),
        parse_mode=None,
    )


def create_access_router(
    service: AccessService,
    read_language: Callable[[int, str], Awaitable[str]] | None = None,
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

    def retired_command_text(actor_id: int, chat_id: int | None, locale: str) -> str:
        if actor_id == chat_id == PILOT_REVIEWER_ID:
            return "Управление бета-тестом перенесено в /admin."
        return _COPY[locale]["forbidden"]

    async def redirect_legacy_command(message: Message) -> None:
        actor_id = message.from_user.id if message.from_user is not None else 0
        await message.answer(
            retired_command_text(actor_id, message.chat.id, await language(message)),
            parse_mode=None,
        )

    async def notify_reviewer(bot: Bot, user: User) -> None:
        if PILOT_REVIEWER_ID not in service.admin_user_ids:
            logger.warning("Pilot reviewer is not a configured administrator")
            return
        locale = await read_language(PILOT_REVIEWER_ID, "ru") if read_language else "ru"
        copy = _COPY[locale]
        name = f"@{user.username}" if user.username else user.full_name
        try:
            await bot.send_message(
                PILOT_REVIEWER_ID,
                copy["request"].format(name=name, id=user.id),
                parse_mode=None,
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text="Открыть заявку" if locale == "ru" else "Відкрити заявку",
                                web_app=WebAppInfo(
                                    url=mini_app_page(mini_app_url, "admin.html")
                                    + f"?view=participants&filter=pending&participant={user.id}"
                                ),
                            )
                        ]
                    ]
                )
                if mini_app_url
                else InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            admit_button(user.id, copy["admit"]),
                        ]
                    ]
                ),
                disable_web_page_preview=True,
            )
        except TelegramAPIError:
            logger.warning("Failed to deliver pilot application to the reviewer")

    async def review(
        bot: Bot, admin_id: int, target: int, *, allow_readmission: bool = False
    ) -> str:
        status = await service.review_request(admin_id, target, allow_readmission=allow_readmission)
        if status != "approved":
            return status
        locale = await read_language(target, "ru") if read_language else "ru"
        try:
            await send_approval_notice(bot, target, locale)
        except TelegramAPIError:
            logger.warning("Failed to deliver pilot approval")
            return "notice_failed"
        return status

    @router.message(CommandStart(), denied)
    async def start(message: Message) -> None:
        await message.answer(
            "Обери мову інтерфейсу та пояснень.\nВыбери язык интерфейса и объяснений.\n"
            "Choose your interface and explanation language:",
            reply_markup=choice_keyboard(LANGUAGES, 2),
            parse_mode=None,
        )

    @router.callback_query(F.data == "pilot_start")
    async def open_start(callback: CallbackQuery) -> None:
        await callback.answer()
        if isinstance(callback.message, Message):
            await start(callback.message)

    @router.message(F.text.in_(set(LANGUAGES)), denied)
    async def request(message: Message) -> None:
        user = message.from_user
        locale = LANGUAGES[message.text]
        status = await service.register_request(
            user.id,
            user.username,
            language=locale,
            update_language=True,
        )
        text = _COPY[locale]["pending" if status == "created" else status]
        keyboard = None
        if mini_app_url:
            page = (
                "privacy.en.html"
                if locale == "en"
                else "privacy.uk.html"
                if locale == "uk"
                else "privacy.html"
            )
            label = (
                "Data and contact"
                if locale == "en"
                else "Дані й контакт"
                if locale == "uk"
                else "Данные и контакт"
            )
            button = InlineKeyboardButton(text=label, url=mini_app_page(mini_app_url, page))
            keyboard = InlineKeyboardMarkup(inline_keyboard=[[button]])
        else:
            text += "\nTelegram: @qqrayzqq"
        try:
            await message.answer(text, reply_markup=keyboard, parse_mode=None)
        finally:
            if status == "created":
                await notify_reviewer(message.bot, user)

    @router.callback_query(F.data.startswith("pilot_admit:"))
    async def admit_callback(callback: CallbackQuery) -> None:
        admin = callback.from_user.id
        locale = await language(callback)
        if mini_app_url:
            chat_id = callback.message.chat.id if isinstance(callback.message, Message) else None
            await callback.answer(retired_command_text(admin, chat_id, locale), show_alert=True)
            return
        if admin not in service.admin_user_ids:
            await callback.answer(_COPY[locale]["forbidden"], show_alert=True)
            return
        statuses = _ADMIN_STATUS_UK if locale == "uk" else _ADMIN_STATUS
        target = parse_user_id(callback.data.removeprefix("pilot_admit:"))
        status = await review(callback.bot, admin, target) if target is not None else "not_found"
        await callback.answer(statuses[status], show_alert=True)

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
        if mini_app_url:
            await redirect_legacy_command(message)
            return
        if message.from_user is None or message.from_user.id not in service.admin_user_ids:
            await message.answer(_COPY[await language(message)]["forbidden"], parse_mode=None)
            return
        rows = await service.list_requests(message.from_user.id)
        locale = await language(message)
        empty = "Заявок поки немає." if locale == "uk" else "Заявок пока нет."
        for offset in range(0, max(len(rows), 1), 40):
            page = rows[offset : offset + 40]
            buttons = [
                [admit_button(ident, f"{_COPY[locale]['admit']} · {ident}")]
                for ident, status, _ in page
                if status == "pending"
            ]
            await message.answer(
                "\n".join(f"{ident}: {status}" for ident, status, _ in page) or empty,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None,
                parse_mode=None,
            )

    @router.message(Command("admit", "revoke"))
    async def admission(message: Message, command: CommandObject) -> None:
        if mini_app_url:
            await redirect_legacy_command(message)
            return
        if message.from_user is None or message.from_user.id not in service.admin_user_ids:
            await message.answer(_COPY[await language(message)]["forbidden"], parse_mode=None)
            return
        target = parse_user_id(command.args)
        if target is None:
            prompt = (
                "Вкажи додатний числовий Telegram ID. Приклад:"
                if await language(message) == "uk"
                else "Укажи положительный числовой Telegram ID. Пример:"
            )
            await message.answer(f"{prompt}\n/{command.command} 123456789", parse_mode=None)
            return
        if command.command == "admit":
            status = await review(message.bot, message.from_user.id, target, allow_readmission=True)
        else:
            status = await service.revoke(message.from_user.id, target)
        statuses = _ADMIN_STATUS_UK if await language(message) == "uk" else _ADMIN_STATUS
        await message.answer(statuses[status], parse_mode=None)

    @router.message(denied)
    async def suggest_start(message: Message) -> None:
        locale = await read_language(message.from_user.id, "") if read_language else ""
        if locale in _COPY:
            text = _COPY[locale]["start_hint"]
            label = _COPY[locale]["start_button"]
        else:
            text = "\n\n".join(_COPY[locale]["start_hint"] for locale in ("uk", "ru", "en"))
            label = "Обрати мову / Выбрать язык / Choose language"
        await message.answer(
            text,
            parse_mode=None,
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text=label, callback_data="pilot_start"),
                    ]
                ]
            ),
        )

    return router

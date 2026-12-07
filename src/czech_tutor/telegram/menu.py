"""Role-specific command discovery and the independent profile entry point."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from urllib.parse import urljoin

from aiogram import Bot
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonCommands,
    MenuButtonWebApp,
    WebAppInfo,
)

from czech_tutor.config import MenuSettings, Settings
from czech_tutor.telegram.localization import ui

logger = logging.getLogger(__name__)

_DESCRIPTIONS = {
    "profile": ("Профиль и настройки", "Профіль і налаштування"),
    "usage": ("Оставшиеся квоты и время пополнения", "Залишок квот і час поповнення"),
    "finish": ("Подвести итоги разговора", "Підбити підсумки розмови"),
    "help": ("Как пользоваться ботом", "Як користуватися ботом"),
    "recover": ("Восстановить сохранённый текст ответа", "Відновити збережений текст відповіді"),
    "reset": ("Начать новый разговор", "Почати новий діалог"),
    "voice": ("Вернуться к последнему голосовому", "Повернутися до останнього голосового"),
    "delete_history": (
        "Удалить учебную историю с подтверждением",
        "Видалити навчальну історію з підтвердженням",
    ),
    "start": ("Начало работы и обновление меню", "Початок роботи й оновлення меню"),
    "pilot_budget": ("Админ: общий бюджет пилота", "Адмін: загальний бюджет пілоту"),
    "pilot_requests": ("Админ: заявки на доступ", "Адмін: заявки на доступ"),
    "admit": ("Админ: допустить пользователя по ID", "Адмін: допустити користувача за ID"),
    "revoke": ("Админ: отозвать доступ по ID", "Адмін: відкликати доступ за ID"),
    "pilot_reports": (
        "Админ: отзывы и сообщения о проблемах", "Адмін: відгуки й повідомлення про проблеми",
    ),
    "pilot_stats": ("Админ: статистика пилота", "Адмін: статистика пілоту"),
    "pilot_feedback": ("Админ: общие отзывы о боте", "Адмін: загальні відгуки про бота"),
}


def command_list(
    language: str, *, is_admin: bool = False, mini_app_url: str | None = None,
    pilot_enabled: bool = False, voice_enabled: bool = False, is_reviewer: bool = False,
) -> list[BotCommand]:
    names = []
    if mini_app_url:
        names.append("profile")
    if pilot_enabled:
        names.append("usage")
        names.append("finish")
    names.extend(("reset", "recover"))
    if voice_enabled:
        names.append("voice")
    if pilot_enabled:
        names.append("delete_history")
    names.extend(("help", "start"))
    if is_admin and pilot_enabled:
        names.extend(("pilot_budget", "pilot_requests", "admit", "revoke"))
        if is_reviewer:
            names.extend(("pilot_reports", "pilot_stats", "pilot_feedback"))
    return [BotCommand(command=name, description=_DESCRIPTIONS[name][language == "uk"])
            for name in names]


def mini_app_page(mini_app_url: str, page: str) -> str:
    base = mini_app_url if mini_app_url.endswith(("/", ".html")) else mini_app_url + "/"
    return urljoin(base, page)


def _profile_url(mini_app_url: str, language: str) -> str:
    return mini_app_page(mini_app_url, "profile.html") + ("?lang=uk" if language == "uk" else "")


def profile_keyboard(mini_app_url: str, language: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=ui("profile", language),
                             web_app=WebAppInfo(url=_profile_url(mini_app_url, language))),
    ]])


def _chat_menu_button(
    mini_app_url: str | None, language: str,
) -> MenuButtonWebApp | MenuButtonCommands:
    if not mini_app_url:
        return MenuButtonCommands()
    return MenuButtonWebApp(text=ui("profile", language),
                            web_app=WebAppInfo(url=_profile_url(mini_app_url, language)))


async def set_command_menu(
    bot: Bot | None, user_id: int, mini_app_url: str | None, language: str,
    *, is_admin: bool = False, pilot_enabled: bool = False, voice_enabled: bool = False,
) -> bool:
    if bot is None:
        return False
    # Admission imports this module for links; defer the shared identity to avoid a cycle.
    from czech_tutor.telegram.access_handlers import PILOT_REVIEWER_ID

    is_reviewer = is_admin and user_id == PILOT_REVIEWER_ID
    try:
        async with asyncio.timeout(5):
            await bot.set_my_commands(
                commands=command_list(language, is_admin=is_admin, mini_app_url=mini_app_url,
                                      pilot_enabled=pilot_enabled, voice_enabled=voice_enabled,
                                      is_reviewer=is_reviewer),
                scope=BotCommandScopeChat(chat_id=user_id), language_code="",
            )
            await bot.set_chat_menu_button(
                chat_id=user_id, menu_button=_chat_menu_button(mini_app_url, language),
            )
        return True
    except Exception:
        # A menu failure does not roll back an already saved preference or reply.
        logger.warning("Failed to update command menu: telegram_user_id=%s", user_id)
        return False


async def configure_commands(
    bot: Bot, settings: Settings | MenuSettings, load_language: Callable[[int], Awaitable[str]],
) -> int:
    """One-off setup, never called on every serverless startup or tutor reply."""
    for locale in ("", "ru", "uk"):
        await bot.set_my_commands(
            commands=command_list(locale, mini_app_url=settings.mini_app_url,
                                  pilot_enabled=settings.pilot_enabled,
                                  voice_enabled=bool(settings.soniox_api_key)),
            scope=BotCommandScopeAllPrivateChats(), language_code=locale,
        )
    await bot.set_chat_menu_button(menu_button=_chat_menu_button(settings.mini_app_url, "ru"))
    failed = 0
    for user_id in sorted(settings.allowed_user_ids | settings.admin_user_ids):
        success = await set_command_menu(
            bot, user_id, settings.mini_app_url, await load_language(user_id),
            is_admin=user_id in settings.admin_user_ids, pilot_enabled=settings.pilot_enabled,
            voice_enabled=bool(settings.soniox_api_key),
        )
        failed += not success
    return failed

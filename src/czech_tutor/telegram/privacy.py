"""First-layer notice before onboarding mutations, voice downloads or generation."""

import re
from urllib.parse import urljoin

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from sqlalchemy.exc import SQLAlchemyError

from czech_tutor.telegram.onboarding import bold_line, telegram_language
from czech_tutor.tutor.errors import StorageError
from czech_tutor.tutor.permissions import PermissionRequired, StalePermission
from czech_tutor.tutor.telegram_notices import TELEGRAM_VERSION, WELCOME, telegram_notice

RIGHTS = {
    "ru": (
        "История не удалена. /delete_history удаляет учебную историю, /reset только "
        "начинает новый контекст. Для доступа, копии, исправления, полного удаления "
        "или возражения напиши @qqrayzqq со своего Telegram-аккаунта. Не присылай "
        "паспорт. Квоты и учёт доступа не сбрасываются. Удаление в Telegram и в базе "
        "— разные действия."
    ),
    "uk": (
        "Історію не видалено. /delete_history видаляє навчальну історію, /reset лише "
        "починає новий контекст. Для доступу, копії, виправлення, повного видалення "
        "чи заперечення напиши @qqrayzqq зі свого Telegram-акаунта. Не надсилай "
        "паспорт. Квоти й облік доступу не скидаються. Видалення в Telegram і в базі "
        "— різні дії."
    ),
    "en": (
        "History has not been deleted. /delete_history removes learning history; "
        "/reset only starts a new context. For access, a copy, correction, full "
        "deletion or objection, contact @qqrayzqq from your Telegram account. Do not "
        "send a passport. Quotas and access accounting are not reset. Telegram and "
        "database deletion are separate actions."
    ),
}

COPY = {
    "ru": dict(
        start="🚀 Начать занятия",
        text_only="Только текст",
        decline="Отказаться",
        voice="Разрешить голосовые",
        type="Продолжить текстом",
        privacy="Конфиденциальность",
        terms="Условия",
        stop_text="Отозвать текстовую практику",
        stop_voice="Отозвать обработку голоса",
        paused="Занятия выключены. Чтобы начать, отправь /start.",
        typing="Голосовые выключены. Можно продолжать текстом.",
        speak="Теперь пришли новое голосовое. Предыдущую запись я не обработаю.",
        current="Текстовая практика включена. Управление разрешениями — /withdraw.",
        none="Нет активных разрешений. Начать можно через /start.",
        inactive="Автоматический отзыв пока недоступен. Напиши @qqrayzqq. Отзыв ещё не выполнен.",
        changed="Разрешение отозвано. Проверь остальные через /withdraw.",
        stale="Эта кнопка устарела. Открой /privacy или /withdraw.",
        error="Действие недоступно. Повтори /privacy позже.",
        unavailable="Голосовые пока недоступны. Для начала отправь /start.",
        contact="Политика и условия — по запросу у @qqrayzqq.",
    ),
    "uk": dict(
        start="🚀 Почати заняття",
        text_only="Лише текст",
        decline="Відмовитися",
        voice="Дозволити голосові",
        type="Продовжити текстом",
        privacy="Конфіденційність",
        terms="Умови",
        stop_text="Відкликати текстову практику",
        stop_voice="Відкликати обробку голосу",
        paused="Заняття вимкнено. Щоб почати, надішли /start.",
        typing="Голосові вимкнено. Можна продовжувати текстом.",
        speak="Тепер надішли нове голосове. Попередній запис я не оброблятиму.",
        current="Текстову практику ввімкнено. Керування дозволами — /withdraw.",
        none="Немає активних дозволів. Почати можна через /start.",
        inactive=(
            "Автоматичне відкликання поки недоступне. Напиши @qqrayzqq. Дозвіл ще не відкликано."
        ),
        changed="Дозвіл відкликано. Перевір решту через /withdraw.",
        stale="Ця кнопка застаріла. Відкрий /privacy або /withdraw.",
        error="Дія недоступна. Повтори /privacy пізніше.",
        unavailable="Голосові поки недоступні. Щоб почати, надішли /start.",
        contact="Політика й умови — за запитом у @qqrayzqq.",
    ),
    "en": dict(
        start="🚀 Start learning",
        text_only="Text only",
        decline="Decline",
        voice="Allow voice messages",
        type="Keep typing",
        privacy="Privacy policy",
        terms="Terms",
        stop_text="Withdraw text practice",
        stop_voice="Withdraw voice processing",
        paused="Practice is off. Send /start to begin.",
        typing="Voice is off. You can keep typing.",
        speak="Send a new voice message now. I won’t process the previous recording.",
        current="Text practice is on. Manage permissions with /withdraw.",
        none="No active permissions. Send /start to begin.",
        inactive=(
            "Automatic withdrawal is currently unavailable. Contact @qqrayzqq. Nothing "
            "has been withdrawn yet."
        ),
        changed="Permission withdrawn. Check any remaining permissions with /withdraw.",
        stale="This button is outdated. Open /privacy or /withdraw.",
        error="Action unavailable. Try /privacy again later.",
        unavailable="Voice is currently unavailable. Send /start to begin.",
        contact="Ask @qqrayzqq for the privacy policy and terms.",
    ),
}
PURPOSE = {"t": "text_practice", "b": "text_practice", "v": "voice_processing"}
BUTTON = re.compile(
    rf"privacy:([tvb]):(grant|refuse|withdraw|resume):([0-9]{{1,10}}):([0-9]{{1,10}}):(ru|uk|en):{TELEGRAM_VERSION}"
)


class PrivacyGate(BaseMiddleware):
    def __init__(
        self, permissions, mini_app_url, *, read_language=None, voice_access=None, allowed_ids=None
    ):
        self.permissions = permissions
        self.mini_app_url = mini_app_url
        self.read_language = read_language
        self.voice_access = voice_access
        self.allowed_ids = allowed_ids

    async def prompt(
        self, bot, user_id, language, *, withdraw=False, voice=False, options=False, start=False
    ):
        labels = COPY[language]
        state = await self.permissions.status(user_id, language)
        rows = []

        def choice(label, code, action):
            revision = state[PURPOSE[code]]["revision"]
            parent = (
                state["text_practice"]["revision"]
                if code == "v"
                else state["voice_processing"]["revision"]
                if code in {"b", "t"} and action == "grant"
                else 0
            )
            payload = f"privacy:{code}:{action}:{revision}:{parent}:{language}:{TELEGRAM_VERSION}"
            return InlineKeyboardButton(text=labels[label], callback_data=payload)

        if not self.permissions.enforced:
            text = state["notice"]
        elif withdraw:
            for code, label in (("t", "stop_text"), ("v", "stop_voice")):
                if state[PURPOSE[code]].get("granted"):
                    rows.append([choice(label, code, "withdraw")])
            text = (
                telegram_notice(language, "text_practice", "withdraw") if rows else labels["none"]
            )
        elif self.allowed_ids is not None and user_id not in self.allowed_ids:
            text = state["notice"]
        elif not state["text_practice"].get("granted"):
            text = telegram_notice(language, "text_practice", "grant")
            voice_state = state["voice_processing"]
            can_voice = self.voice_access is not None and await self.voice_access(user_id)
            # A previous withdrawal must survive a new /start.
            use_voice = can_voice and (not voice_state["revision"] or voice_state.get("granted"))
            rows.append([choice("start", "b" if use_voice else "t", "grant")])
            if options:
                if use_voice:
                    rows.append([choice("text_only", "t", "grant")])
                rows.append([choice("decline", "t", "refuse")])
        elif start:
            text = WELCOME[language]
            rows.append([choice("start", "t", "resume")])
        elif voice and not state["voice_processing"].get("granted"):
            text = telegram_notice(language, "voice_processing", "grant")
            if self.mini_app_url:
                rows = [
                    [
                        InlineKeyboardButton(
                            text={"ru": "Настройки", "uk": "Налаштування", "en": "Settings"}[
                                language
                            ],
                            url=urljoin(self.mini_app_url, f"permissions.html?lang={language}"),
                        )
                    ]
                ]
        else:
            text = labels["current"]
        if self.mini_app_url:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=labels[kind],
                        url=urljoin(self.mini_app_url, f"/{kind}?lang={language}"),
                    )
                    for kind in ("privacy", "terms")
                ]
            )
        else:
            # Keep the versioned message unchanged even when no site is configured.
            rows.append([InlineKeyboardButton(text=labels["contact"], url="https://t.me/qqrayzqq")])
        await bot.send_message(
            chat_id=user_id,
            text=text,
            entities=[bold_line(text, text.splitlines()[0])] if text.startswith("Ahoj!") else None,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            parse_mode=None,
        )

    async def decision(self, event, bot, language):
        callback = event.callback_query
        actor, origin = callback.from_user, callback.message
        match = BUTTON.fullmatch(callback.data or "")
        if not self.permissions.enforced or not match or not isinstance(origin, Message):
            await callback.answer(COPY[language]["stale"], show_alert=True)
            return
        code, action, revision, parent, lang = match.groups()
        purpose = PURPOSE[code]
        # A client can submit arbitrary callback data. Bind it to the actual bot message.
        if (
            not origin.from_user
            or origin.from_user.id != bot.id
            or origin.text
            != (WELCOME[lang] if action == "resume" else telegram_notice(lang, purpose, action))
            or not origin.reply_markup
            or not any(
                button.callback_data == callback.data
                for row in origin.reply_markup.inline_keyboard
                for button in row
            )
        ):
            await callback.answer(COPY[language]["stale"], show_alert=True)
            return
        if (
            action in {"grant", "resume"}
            and self.allowed_ids is not None
            and actor.id not in self.allowed_ids
        ):
            await callback.answer(COPY[lang]["stale"], show_alert=True)
            return
        if (
            action == "grant"
            and code in {"v", "b"}
            and self.voice_access
            and not await self.voice_access(actor.id)
        ):
            await callback.answer(COPY[lang]["unavailable"], show_alert=True)
            return
        try:
            if action == "resume":
                state = (await self.permissions.status(actor.id, lang))["text_practice"]
                if not state["granted"] or state["revision"] != int(revision) or code != "t":
                    raise StalePermission("Practice status changed.")
                changed = True
            elif code in {"b", "t"} and action == "grant":
                changed = await self.permissions.begin_practice(
                    actor.id,
                    code == "b",
                    TELEGRAM_VERSION,
                    int(revision),
                    int(parent),
                    lang,
                    "telegram",
                )
            else:
                changed = await self.permissions.change(
                    actor.id,
                    purpose,
                    action,
                    TELEGRAM_VERSION,
                    int(revision),
                    lang,
                    "telegram",
                    text_revision=int(parent),
                )
        except StalePermission:
            await callback.answer(COPY[lang]["stale"], show_alert=True)
            return
        try:
            await callback.answer()
        except TelegramBadRequest:
            # A late acknowledgement must not lose the transition after a committed choice.
            pass
        if not changed:
            return
        if action in {"grant", "resume"} and code in {"t", "b"}:
            await self.permissions.require(actor.id)
            # Continue via the existing CommandStart filters, including pilot admission.
            # Never forward the original learner input, audio, or the bot as the actor.
            start = Message(
                message_id=origin.message_id,
                date=origin.date,
                chat=origin.chat,
                from_user=actor,
                text="/start",
            ).as_(bot)
            return Update(update_id=event.update_id, message=start).as_(bot)
        if action == "withdraw":
            key = "changed"
        elif code == "v":
            key = "speak" if action == "grant" else "typing"
        else:
            key = "paused"
        await bot.send_message(chat_id=actor.id, text=COPY[lang][key], parse_mode=None)

    async def __call__(self, handler, event: Update, data):
        callback = event.callback_query
        message = callback.message if callback else event.message
        actor = callback.from_user if callback else message.from_user if message else None
        if (
            not actor
            or not message
            or message.chat.type != "private"
            or message.chat.id != actor.id
        ):
            if self.permissions.enforced and (callback or event.message):
                return None
            return await handler(event, data)
        language = telegram_language(actor.language_code)
        try:
            routed = await self.route(event, data.get("bot"), actor, language)
        except (SQLAlchemyError, StorageError, PermissionRequired):
            await data["bot"].send_message(
                chat_id=actor.id, text=COPY[language]["error"], parse_mode=None
            )
            return None
        if routed is not None:
            return await handler(routed, data)

    async def route(self, event, bot, actor, language):
        message, callback = event.message, event.callback_query
        payload = callback.data or "" if callback else ""
        raw = message.text or "" if message else ""
        words = raw.split(maxsplit=1) if raw.startswith("/") else []
        command = words[0].split("@")[0] if words else ""
        enabled = self.permissions.enforced
        if (
            not enabled
            and command not in ("/privacy", "/withdraw", "/data_rights")
            and not payload.startswith("privacy:")
        ):
            return event
        if (
            command == "/start"
            and self.allowed_ids is not None
            and actor.id not in self.allowed_ids
        ):
            return
        if (
            self.read_language
            and enabled
            and (command in ("/privacy", "/withdraw", "/data_rights", "/start"))
        ):
            language = await self.read_language(actor.id, language)
        if command == "/data_rights":
            await bot.send_message(chat_id=actor.id, text=RIGHTS[language], parse_mode=None)
            return
        if command == "/withdraw" and not enabled:
            await bot.send_message(
                chat_id=actor.id, text=COPY[language]["inactive"], parse_mode=None
            )
            return
        if command in ("/privacy", "/withdraw", "/start"):
            await self.prompt(
                bot,
                actor.id,
                language,
                withdraw=command == "/withdraw",
                options=command == "/privacy",
                start=command == "/start",
            )
            return
        if payload.startswith("privacy:"):
            return await self.decision(event, bot, language)
        if command in ("/profile", "/reset", "/delete_history", "/help", "/usage", "/admin"):
            return event
        if payload.startswith(("history_delete:", "remind:off:", "remind:later:")):
            return event
        if self.allowed_ids is not None and actor.id not in self.allowed_ids:
            return
        voice = (
            command == "/voice" or bool(message and message.voice) or payload.startswith("voice:")
        )
        if await self.permissions.allowed(actor.id, voice=voice):
            return event
        if callback:
            await callback.answer()
        if self.read_language:
            language = await self.read_language(actor.id, language)
        await self.prompt(bot, actor.id, language, voice=voice)

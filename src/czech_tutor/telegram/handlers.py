import logging
from collections.abc import Awaitable, Callable

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, ReplyKeyboardRemove

from czech_tutor.telegram.chat_actions import chat_action
from czech_tutor.telegram.localization import ui
from czech_tutor.telegram.menu import command_list, profile_keyboard, set_command_menu
from czech_tutor.telegram.onboarding import (
    LANGUAGES,
    LEVELS,
    bold_line,
    choice_keyboard,
    telegram_language,
)
from czech_tutor.telegram.reply_sender import NoticeActions, SpeechActions, send_tutor_reply
from czech_tutor.telegram.request_guard import RequestGuardActions, RequestGuardMiddleware
from czech_tutor.telegram.voice_handlers import (
    VoiceActions,
    clear_obsolete_controls,
    present_voice_input,
    register_voice_handlers,
)
from czech_tutor.tutor.beta_admin import OWNER_ID
from czech_tutor.tutor.beta_observability import (
    IncomingEventMiddleware,
    SessionFactory,
    record_incident,
)
from czech_tutor.tutor.context import PracticeContext
from czech_tutor.tutor.errors import (
    InputTooLongError,
    LLMError,
    StorageError,
)
from czech_tutor.tutor.practice import next_step_instruction
from czech_tutor.tutor.practice_outcome import PracticeStartOutcome, PracticeStatus
from czech_tutor.tutor.profile_service import ChatPreferences
from czech_tutor.tutor.schemas import ReplyToSend
from czech_tutor.tutor.usage_policy import UsageSnapshot
from czech_tutor.tutor.voice_schemas import EmptyVoiceTextError

logger = logging.getLogger(__name__)


def create_router(
    allowed_user_ids: frozenset[int],
    reply_to_text: Callable[[int, str | None, int, int, str], Awaitable[ReplyToSend | None]],
    confirm_reply_sent: Callable[[int, int, int], Awaitable[None]],
    mini_app_url: str | None = None,
    voice_actions: VoiceActions | None = None,
    speech_actions: SpeechActions | None = None,
    notice_actions: NoticeActions | None = None,
    load_language: Callable[[int], Awaitable[str]] | None = None,
    reset_context: Callable[[int, str | None, int, int], Awaitable[str | None]] | None = None,
    request_guard: RequestGuardActions | None = None,
    has_access: Callable[[int], Awaitable[bool]] | None = None,
    pilot_enabled: bool = False,
    admin_user_ids: frozenset[int] = frozenset(),
    preferences: ChatPreferences | None = None,
    load_usage: Callable[[int], Awaitable[UsageSnapshot]] | None = None,
    observability_factory: SessionFactory | None = None,
    voice_allowed: Callable[[int], Awaitable[bool]] | None = None,
) -> Router:
    router = Router(name="local_text_bot")

    async def allowed(event) -> bool:
        return event.from_user is not None and (
            await has_access(event.from_user.id)
            if has_access is not None
            else event.from_user.id in allowed_user_ids
        )

    router.message.filter(
        F.chat.type == ChatType.PRIVATE,
        allowed,
    )
    router.callback_query.filter(
        F.message.chat.type == ChatType.PRIVATE,
        allowed,
    )
    if observability_factory is not None:
        router.message.middleware(IncomingEventMiddleware(
            observability_factory, excluded_user_ids=frozenset({OWNER_ID}),
            excluded_texts=(frozenset(LANGUAGES) | frozenset(LEVELS))
            if preferences is not None else frozenset(),
        ))
    if request_guard is not None:
        router.message.middleware(RequestGuardMiddleware(request_guard))
        router.callback_query.middleware(RequestGuardMiddleware(request_guard))

    async def language(user_id: int) -> str:
        return await load_language(user_id) if load_language else "ru"

    def shortcuts(locale: str, *, welcome_only: bool = False) -> str:
        commands = command_list(locale, mini_app_url=mini_app_url, pilot_enabled=pilot_enabled,
                                voice_enabled=voice_actions is not None)
        return "\n".join(
            ui("finish_shortcut", locale) if command.command == "finish"
            else f"/{command.command} — {command.description.lower()}"
            for command in commands
            if not welcome_only or command.command in {
                "profile", "usage", "finish", "reset", "help",
            }
        )

    async def refresh_menu(message: Message, locale: str) -> None:
        await set_command_menu(
            message.bot, message.from_user.id, mini_app_url, locale,
            is_admin=message.from_user.id in admin_user_ids, pilot_enabled=pilot_enabled,
            voice_enabled=voice_actions is not None,
        )

    async def welcome(user_id: int, locale: str) -> str:
        parts = [ui("start_voice" if voice_actions else "start_text", locale),
                 ui("start_hint", locale)]
        if mini_app_url:
            parts.append(ui("start_feedback", locale))
        if load_usage is not None and user_id not in admin_user_ids:
            try:
                usage = await load_usage(user_id)
            except Exception as error:
                logger.warning("Welcome quota lookup failed (%s)", type(error).__name__)
            else:
                if usage.period != "admin":
                    parts.append(ui(
                        "start_quota_voice" if voice_actions else "start_quota_text", locale,
                        voices=usage.asr_remaining, replies=usage.llm_remaining,
                    ))
        return "\n\n".join([*parts, shortcuts(locale, welcome_only=True)])

    @router.message(CommandStart(), flags={"concurrency_exempt": True})
    async def start(message: Message) -> None:
        user = message.from_user
        if preferences is None:
            locale = await language(user.id)
            await refresh_menu(message, locale)
            await message.answer(await welcome(user.id, locale), parse_mode=None)
            return
        locale, level = await preferences.open(
            user.id, user.username, telegram_language(user.language_code)
        )
        await refresh_menu(message, locale)
        parts = [ui("setup_language", locale)]
        if level:
            parts.append(ui("setup_existing", locale, level=level))
        await message.answer("\n\n".join(parts), reply_markup=choice_keyboard(LANGUAGES, 2),
                             parse_mode=None)

    if preferences is not None:
        @router.message(F.text.in_(set(LANGUAGES)), flags={"concurrency_exempt": True})
        async def choose_language(message: Message) -> None:
            user = message.from_user
            locale = LANGUAGES[message.text]
            await preferences.choose_language(user.id, user.username, locale)
            await refresh_menu(message, locale)
            await message.answer(ui("setup_level", locale), reply_markup=choice_keyboard(LEVELS, 3),
                                 parse_mode=None)

        @router.message(F.text.in_(set(LEVELS)), flags={"concurrency_exempt": True})
        async def choose_level(message: Message) -> None:
            user = message.from_user
            level = LEVELS[message.text]
            locale = await preferences.choose_level(
                user.id, user.username, telegram_language(user.language_code), level,
            )
            await refresh_menu(message, locale)
            with_voice = voice_actions is not None and (
                voice_allowed is None or await voice_allowed(user.id)
            )
            hint = (
                f"{ui('setup_voice', locale)} {ui('setup_hint', locale)}"
                if with_voice else ui("setup_text_hint", locale)
            )
            question = "Ahoj! Jak se máš? Co jsi dnes dělal?"
            text = (
                f"{ui('setup_done', locale, level=level)}\n\n{hint}\n\n"
                f"{question}\n{ui('setup_translation', locale)}"
            )
            await message.answer(
                text, entities=[bold_line(text, question)],
                reply_markup=ReplyKeyboardRemove(), parse_mode=None,
            )

    @router.message(Command("profile"), flags={"concurrency_exempt": True})
    async def profile(message: Message) -> None:
        locale = await language(message.from_user.id)
        await message.answer(
            ui("profile_open" if mini_app_url else "profile_unavailable", locale),
            reply_markup=profile_keyboard(mini_app_url, locale) if mini_app_url else None,
            parse_mode=None,
        )

    @router.message(Command("help"), flags={"concurrency_exempt": True})
    async def help_message(message: Message) -> None:
        locale = await language(message.from_user.id)
        await message.answer(ui("help_intro", locale) + "\n\n" + shortcuts(locale), parse_mode=None)

    @router.message(Command("reset"), flags={"concurrency_exempt": True})
    async def reset(message: Message) -> None:
        if message.from_user is None:
            return
        try:
            if reset_context is None:
                raise StorageError("Conversation reset is not configured.")
            locale = await reset_context(
                message.from_user.id,
                message.from_user.username,
                message.chat.id,
                message.message_id,
            )
        except StorageError:
            await message.answer(
                ui("reset_error", await language(message.from_user.id)), parse_mode=None
            )
            return
        if locale is not None:
            await message.answer(ui("reset_done", locale), parse_mode=None)
            await clear_obsolete_controls(message, message.from_user.id, voice_actions)

    register_voice_handlers(
        router,
        voice_actions,
        confirm_reply_sent,
        mini_app_url,
        speech_actions,
        load_language,
        notice_actions,
        observability_factory,
    )

    @router.message(F.text.startswith("/"), flags={"concurrency_exempt": True})
    async def unknown_command(message: Message) -> None:
        await message.answer(ui("command_unknown", await language(message.from_user.id)),
                             parse_mode=None)

    @router.message(F.text)
    async def handle_text(
        message: Message, practice_context: PracticeContext | None = None,
    ) -> PracticeStartOutcome | None:
        def outcome(
            status: PracticeStatus, *, retry_available: bool = True,
        ) -> PracticeStartOutcome | None:
            return (PracticeStartOutcome(status, retry_available)
                    if practice_context is not None else None)

        if message.text is None or message.from_user is None:
            return
        try:
            if voice_actions is not None and message.message_id >= 0:
                edited = await voice_actions.submit_edit(
                    message.from_user.id, message.chat.id, message.message_id, message.text
                )
                if edited is not None:
                    await present_voice_input(
                        message,
                        edited,
                        mini_app_url,
                        remember_card=getattr(voice_actions, "remember_card", None),
                        claim_card=getattr(voice_actions, "claim_card", None),
                        release_card=getattr(voice_actions, "release_card", None),
                        reconcile_card=getattr(voice_actions, "reconcile_card", None),
                        owner_id=message.from_user.id,
                    )
                    return
            async with chat_action(message.bot, message.chat.id, action="typing"):
                answer = await reply_to_text(
                    message.from_user.id,
                    message.from_user.username,
                    message.chat.id,
                    message.message_id,
                    message.text,
                    **({"practice_context": practice_context}
                       if practice_context is not None else {}),
                )
        except InputTooLongError as error:
            await record_incident(
                observability_factory, message.from_user.id, "text", "input_limit",
                outcome="rejected", telegram_message_id=message.message_id,
            )
            try:
                await message.answer(
                    ui(
                        "input_limit",
                        await language(message.from_user.id),
                        max_chars=error.max_chars,
                    ),
                    parse_mode=None,
                )
            except Exception:
                logger.warning(
                    "Failed to send Telegram input limit notification: "
                    "telegram_chat_id=%s telegram_message_id=%s",
                    message.chat.id,
                    message.message_id,
                )
                raise
            return outcome("unavailable")
        except EmptyVoiceTextError:
            await record_incident(
                observability_factory, message.from_user.id, "text", "empty_input",
                outcome="rejected", telegram_message_id=message.message_id,
            )
            await message.answer(
                ui("empty_text", await language(message.from_user.id)),
                parse_mode=None,
            )
            return outcome("unavailable")
        except (LLMError, StorageError) as error:
            await record_incident(
                observability_factory, message.from_user.id, "text",
                "llm_failed" if isinstance(error, LLMError) else "storage_failed",
                severity="error", outcome="failed", telegram_message_id=message.message_id,
            )
            try:
                await message.answer(
                    ui("error", await language(message.from_user.id)),
                    parse_mode=None,
                )
            except Exception:
                logger.warning(
                    "Failed to send Telegram error notification: "
                    "telegram_chat_id=%s telegram_message_id=%s",
                    message.chat.id,
                    message.message_id,
                )
                raise
            return outcome("unavailable")

        if answer is None:
            return outcome("duplicate", retry_available=False)

        if practice_context is not None and message.message_id < 0:
            instruction = next_step_instruction(
                message.text, answer.interface_language, answer.reply_cs
            )
            if instruction:
                answer = answer.model_copy(update={"practice_instruction": instruction})

        await clear_obsolete_controls(message, message.from_user.id, voice_actions)
        try:
            sent = await send_tutor_reply(
                message,
                message.from_user.id,
                answer,
                mini_app_url,
                speech_actions,
                notice_actions,
                observability_factory,
            )
        except Exception:
            logger.warning("Failed to send tutor reply: reply_id=%s", answer.reply_id)
            raise
        if sent is None:
            return outcome("unavailable")
        try:
            await confirm_reply_sent(answer.reply_id, sent.chat.id, sent.message_id)
        except StorageError:
            await record_incident(observability_factory, message.from_user.id, "delivery",
                                  "receipt_unknown", reply_id=answer.reply_id,
                                  telegram_message_id=sent.message_id)
            logger.warning(
                "Telegram reply delivery is unconfirmed: reply_id=%s "
                "telegram_chat_id=%s telegram_message_id=%s",
                answer.reply_id,
                sent.chat.id,
                sent.message_id,
            )
        return outcome("started", retry_available=False)

    return router

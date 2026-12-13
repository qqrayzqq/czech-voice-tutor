"""Telegram presentation for persisted voice input and reply recovery."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from io import BytesIO

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from czech_tutor.integrations.openai_chat import PayloadLimitError
from czech_tutor.integrations.soniox import SubmissionRejected
from czech_tutor.telegram.chat_actions import chat_action as record_voice_action
from czech_tutor.telegram.keyboards import (
    build_voice_status_keyboard,
)
from czech_tutor.telegram.localization import ui
from czech_tutor.telegram.reply_sender import NoticeActions, SpeechActions, send_tutor_reply
from czech_tutor.telegram.voice_cards import MissingVoiceCard, render_voice_card
from czech_tutor.tutor.beta_observability import SessionFactory, record_incident
from czech_tutor.tutor.errors import (
    ActiveVoiceJobError,
    ASRError,
    InputTooLongError,
    LLMError,
    StorageError,
)
from czech_tutor.tutor.voice_retry import VoiceRetry
from czech_tutor.tutor.voice_schemas import (
    MAX_VOICE_BYTES,
    MAX_VOICE_SECONDS,
    EmptyVoiceTextError,
    VoiceInput,
    VoiceReply,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VoiceActions:
    process: Callable[[int, str | None, int, int, str, bytes], Awaitable[VoiceInput | None]]
    load: Callable[[int, int | None], Awaitable[VoiceInput | None]]
    request_edit: Callable[[int, int, int], Awaitable[VoiceInput | None]]
    submit_edit: Callable[[int, int, int, str], Awaitable[VoiceInput | None]]
    confirm: Callable[[int, int, int, bool], Awaitable[VoiceReply | None]]
    cancel: Callable[[int, int, int], Awaitable[bool]]
    release_reply: Callable[[int, int, str], Awaitable[None]]
    confirm_with_cleanup: (
        Callable[[int, int, int, bool, Callable[[], Awaitable[None]]], Awaitable[VoiceReply | None]]
        | None
    ) = None
    advance: Callable[[int, VoiceInput], Awaitable[VoiceReply | None]] | None = None
    remember_card: Callable[[int, int, int, str | None], Awaitable[bool]] | None = None
    claim_card: Callable[..., Awaitable[str | None]] | None = None
    release_card: Callable[[int, int, str], Awaitable[bool]] | None = None
    reconcile_card: Callable[[Bot, int, int], Awaitable[bool]] | None = None
    obsolete_cards: Callable[[int], Awaitable[list[int]]] | None = None
    cleanup: Callable[[int], Awaitable[None]] | None = None
    process_with_duration: Callable[..., Awaitable[VoiceInput | None]] | None = None
    before_download: Callable[[int], Awaitable[None]] | None = None
    retries: Callable[..., Awaitable[list[VoiceRetry]]] | None = None


class _VoiceFileTooLarge(ValueError):
    pass


class _LimitedBuffer(BytesIO):
    def write(self, data: bytes) -> int:
        if self.tell() + len(data) > MAX_VOICE_BYTES:
            raise _VoiceFileTooLarge
        return super().write(data)


@asynccontextmanager
async def voice_cleanup(actions: VoiceActions, user_id: int) -> AsyncIterator[None]:
    """Overlap free cleanup with reply preparation, and join it before handler exit."""
    cleanup = getattr(actions, "cleanup", None)
    if cleanup is None:
        yield
        return

    async def run() -> None:
        try:
            await cleanup(user_id)
        except Exception:
            logger.warning("Voice resource cleanup failed")

    task = asyncio.create_task(run())
    cancelled = False
    try:
        await asyncio.sleep(0)
        yield
    except asyncio.CancelledError:
        cancelled = True
        task.cancel()
        raise
    finally:
        try:
            await task
        except asyncio.CancelledError:
            if not cancelled:
                raise


def voice_confirmation_text(text: str, language: str = "ru") -> str:
    return ui("confirmation", language, text=text)


async def present_voice_input(
    message: Message,
    voice: VoiceInput | None,
    mini_app_url: str | None = None,
    *,
    remember_card: Callable[[int, int, int, str | None], Awaitable[bool]] | None = None,
    owner_id: int | None = None,
    claim_card: Callable[..., Awaitable[str | None]] | None = None,
    release_card: Callable[[int, int, str], Awaitable[bool]] | None = None,
    reconcile_card: Callable[[Bot, int, int], Awaitable[bool]] | None = None,
    language: str = "ru",
    allow_replacement: bool = False,
) -> None:
    text, keyboard = render_voice_card(voice, mini_app_url, language)
    missing_card_state: VoiceInput | None = None
    if (
        voice is not None
        and voice.card_message_id
        and voice.card_message_id > 0
        and reconcile_card is not None
        and owner_id is not None
    ):
        try:
            if await reconcile_card(message.bot, owner_id, voice.job_id):
                return
        except MissingVoiceCard as exc:
            if not allow_replacement:
                return
            missing_card_state = exc.state
        else:
            return
    if voice is not None and voice.card_message_id == 0:
        if not allow_replacement:
            return
        if voice.card_lease_active:
            await message.answer(ui("card_in_flight", language), parse_mode=None)
            return
    if (
        voice is not None
        and voice.card_message_id
        and voice.card_message_id > 0
        and missing_card_state is None
    ):
        try:
            await message.bot.edit_message_text(
                chat_id=message.chat.id,
                message_id=voice.card_message_id,
                text=text,
                parse_mode=None,
                reply_markup=keyboard,
            )
        except TelegramAPIError as error:
            err_str = str(error).lower()
            if allow_replacement and "message to edit not found" in err_str:
                missing_card_state = voice
            else:
                if "message is not modified" not in err_str:
                    logger.warning("Failed to update voice card: job_id=%s", voice.job_id)
                return
        else:
            return

    target_voice = missing_card_state if missing_card_state is not None else voice
    if target_voice is not None:
        text, keyboard = render_voice_card(target_voice, mini_app_url, language)

    token: str | None = None
    if target_voice is not None and claim_card is not None and owner_id is not None:
        expected_id = target_voice.card_message_id
        token = await claim_card(
            owner_id,
            target_voice.job_id,
            expected_id,
            allow_recovery=allow_replacement,
        )
        if token is None:
            return

    try:
        sent = await message.answer(text, parse_mode=None, reply_markup=keyboard)
    except TelegramAPIError as error:
        logger.warning(
            "Failed to send voice card: job_id=%s error=%s",
            getattr(target_voice, "job_id", None),
            error,
        )
        if (
            target_voice is not None
            and release_card is not None
            and owner_id is not None
            and token is not None
            and isinstance(error, (TelegramForbiddenError, TelegramBadRequest))
        ):
            try:
                await release_card(owner_id, target_voice.job_id, token)
            except Exception:
                pass
        return

    if (
        target_voice is not None
        and remember_card is not None
        and owner_id is not None
        and token is not None
    ):
        try:
            recorded = await remember_card(owner_id, target_voice.job_id, sent.message_id, token)
            if recorded and reconcile_card is not None:
                try:
                    await reconcile_card(message.bot, owner_id, target_voice.job_id)
                except MissingVoiceCard:
                    pass
        except StorageError:
            logger.warning("Failed to record voice card: job_id=%s", target_voice.job_id)


async def _offer_retry(message: Message, choice: VoiceRetry, language: str) -> None:
    text = ui("retry_text" if choice.has_text else "retry_audio", language)
    if choice.duration:
        text = ui("retry_duration", language, seconds=choice.duration) + "\n\n" + text
    button = InlineKeyboardButton(
        text=ui("retry_voice", language),
        callback_data=f"voice:retry:{choice.job_id}:{choice.revision}",
    )
    await message.answer(
        text, parse_mode=None, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]])
    )


async def _voice_error(message: Message, error: Exception, language: str = "ru") -> None:
    if isinstance(error, InputTooLongError):
        text = ui("input_limit", language, max_chars=error.max_chars)
    elif isinstance(error, EmptyVoiceTextError):
        text = ui("empty_text", language)
    elif isinstance(error, ASRError):
        text = ui("asr_error", language)
    else:
        text = ui("voice_error", language)
    await message.answer(text, parse_mode=None)


async def _remove_markup(message: Message) -> None:
    try:
        await message.edit_reply_markup(reply_markup=None)
    except Exception:
        logger.warning("Failed to remove voice buttons: telegram_message_id=%s", message.message_id)


async def clear_obsolete_controls(
    message: Message, user_id: int, actions: VoiceActions | None
) -> None:
    lookup = getattr(actions, "obsolete_cards", None)
    if lookup is None:
        return
    try:
        ids = await lookup(user_id)
        for message_id in ids:
            try:
                await message.bot.edit_message_reply_markup(
                    chat_id=message.chat.id, message_id=message_id, reply_markup=None
                )
            except TelegramAPIError:
                pass
    except StorageError:
        logger.warning("Failed to find obsolete voice controls: telegram_user_id=%s", user_id)


async def _send_voice_reply(
    message: Message,
    user_id: int,
    result: VoiceReply,
    actions: VoiceActions,
    confirm_reply_sent: Callable[[int, int, int], Awaitable[None]],
    mini_app_url: str | None,
    speech_actions: SpeechActions | None = None,
    notice_actions: NoticeActions | None = None,
    observability_factory: SessionFactory | None = None,
) -> None:
    answer = result.reply
    await clear_obsolete_controls(message, user_id, actions)
    try:
        sent = await send_tutor_reply(
            message, user_id, answer, mini_app_url, speech_actions, notice_actions,
            observability_factory,
        )
    except Exception:
        logger.warning("Failed to send saved voice reply: reply_id=%s", answer.reply_id)
        try:
            await actions.release_reply(user_id, result.job_id, result.delivery_token)
        except Exception:
            logger.warning("Failed to release voice reply delivery: job_id=%s", result.job_id)
        try:
            await message.answer(
                ui("delivery_error", answer.interface_language),
                parse_mode=None,
                reply_markup=build_voice_status_keyboard(
                    result.job_id, result.revision, recover=True, language=answer.interface_language
                ),
            )
        except Exception:
            logger.warning("Failed to send voice recovery notice: job_id=%s", result.job_id)
        return
    if sent is None:
        return
    try:
        await confirm_reply_sent(answer.reply_id, sent.chat.id, sent.message_id)
    except StorageError:
        await record_incident(observability_factory, user_id, "delivery", "receipt_unknown",
                              reply_id=answer.reply_id, job_id=result.job_id,
                              telegram_message_id=sent.message_id)
        logger.warning("Telegram voice reply delivery is unconfirmed: reply_id=%s", answer.reply_id)

    if result.fallback_input is not None:
        await present_voice_input(
            message,
            result.fallback_input,
            mini_app_url,
            remember_card=getattr(actions, "remember_card", None),
            claim_card=getattr(actions, "claim_card", None),
            release_card=getattr(actions, "release_card", None),
            reconcile_card=getattr(actions, "reconcile_card", None),
            owner_id=user_id,
        )


def register_voice_handlers(
    router: Router,
    actions: VoiceActions | None,
    confirm_reply_sent: Callable[[int, int, int], Awaitable[None]],
    mini_app_url: str | None,
    speech_actions: SpeechActions | None = None,
    load_language: Callable[[int], Awaitable[str]] | None = None,
    notice_actions: NoticeActions | None = None,
    observability_factory: SessionFactory | None = None,
) -> None:
    async def incident(
        message: Message, code: str, *, user_id: int | None = None, job_id: int | None = None
    ) -> None:
        await record_incident(
            observability_factory,
            user_id or message.chat.id,
            "voice",
            code,
            outcome="rejected"
            if code in {"duration_limit", "size_limit", "active_job"}
            else "failed",
            job_id=job_id,
            telegram_message_id=message.message_id,
            event_key=f"voice:{user_id or message.chat.id}:{job_id}:{code}" if job_id else None,
        )

    async def failure(
        message: Message, error: Exception, *, user_id: int | None = None, job_id: int | None = None
    ) -> None:
        code = (
            "no_speech"
            if isinstance(error, EmptyVoiceTextError)
            else "asr_rejected"
            if isinstance(error, SubmissionRejected)
            else "context_limit"
            if isinstance(error, PayloadLimitError)
            else "asr_failed"
            if isinstance(error, ASRError)
            else "llm_failed"
            if isinstance(error, LLMError)
            else "storage_failed"
            if isinstance(error, StorageError)
            else "input_limit"
            if isinstance(error, InputTooLongError)
            else "processing_failed"
        )
        uid = user_id or message.chat.id
        choices = []
        if getattr(actions, "retries", None) and isinstance(error, (ASRError, LLMError)):
            try:
                choices = await actions.retries(
                    uid, **({"job_id": job_id} if job_id else {"message_id": message.message_id})
                )
            except StorageError:
                logger.warning("Voice retry lookup failed")
        if choices:
            job_id = choices[0].job_id
        await incident(message, code, user_id=user_id, job_id=job_id)
        if choices:
            await _offer_retry(message, choices[0], await locale(uid))
            return
        await _voice_error(message, error, await locale(uid))

    async def locale(user_id: int) -> str:
        return await load_language(user_id) if load_language else "ru"

    async def present(
        message: Message, voice: VoiceInput | None, user_id: int, *, restore: bool = False
    ) -> None:
        if voice is not None:
            code = {
                "empty": "no_speech", "too_long": "input_limit", "asr_error": "asr_failed",
                "upload_failed": "asr_failed", "submission_uncertain": "asr_failed",
                "generation_failed": "llm_failed", "generation_interrupted": "processing_failed",
            }.get(voice.failure_reason)
            if code is not None:
                await incident(message, code, user_id=user_id, job_id=voice.job_id)
        if voice and voice.status == "failed" and getattr(actions, "retries", None):
            choices = await actions.retries(user_id, job_id=voice.job_id)
            if choices:
                await _offer_retry(message, choices[0], await locale(user_id))
                return
        if (
            voice is not None
            and voice.status == "awaiting_confirmation"
            and voice.revision == 0
            and getattr(actions, "advance", None) is not None
        ):
            result = await actions.advance(user_id, voice)
            if result is not None:
                await _send_voice_reply(
                    message,
                    user_id,
                    result,
                    actions,
                    confirm_reply_sent,
                    mini_app_url,
                    speech_actions,
                    notice_actions,
                    observability_factory,
                )
            return
        await present_voice_input(
            message,
            voice,
            mini_app_url,
            remember_card=getattr(actions, "remember_card", None),
            claim_card=getattr(actions, "claim_card", None),
            release_card=getattr(actions, "release_card", None),
            reconcile_card=getattr(actions, "reconcile_card", None),
            owner_id=user_id,
            language=await locale(user_id),
            allow_replacement=restore,
        )

    async def not_connected(message: Message) -> None:
        await message.answer(ui("not_connected", await locale(message.chat.id)), parse_mode=None)

    @router.message(Command("voice"))
    async def restore_voice(message: Message) -> None:
        if message.from_user is None:
            return
        if actions is None:
            await not_connected(message)
            return
        try:
            uid = message.from_user.id
            voice = await actions.load(uid, None)
            retries = getattr(actions, "retries", None)
            if retries and voice and voice.status in {"confirmed", "failed"}:
                choices = await retries(uid)
                for choice in choices:
                    await _offer_retry(message, choice, await locale(uid))
                if not voice.pending_replies and not voice.can_recover_reply:
                    if choices:
                        return
                    if voice.status == "confirmed" and not voice.failure_reason:
                        await message.answer(ui("voice_done", await locale(uid)), parse_mode=None)
                        return
            await present(message, voice, uid, restore=True)
        except (ASRError, StorageError, LLMError) as error:
            await failure(message, error)

    @router.message(F.voice)
    async def handle_voice(message: Message) -> None:
        if message.voice is None or message.from_user is None:
            return
        if actions is None:
            await incident(message, "not_connected")
            await not_connected(message)
            return
        if message.voice.duration > MAX_VOICE_SECONDS:
            await incident(message, "duration_limit")
            await message.answer(
                ui("duration", await locale(message.from_user.id)), parse_mode=None
            )
            return
        if message.voice.file_size is not None and message.voice.file_size > MAX_VOICE_BYTES:
            await incident(message, "size_limit")
            await message.answer(ui("size", await locale(message.from_user.id)), parse_mode=None)
            return
        if before_download := getattr(actions, "before_download", None):
            await before_download(message.from_user.id)
        try:
            with _LimitedBuffer() as buffer:
                await message.bot.download(message.voice.file_id, destination=buffer)
                audio_bytes = buffer.getvalue()
        except _VoiceFileTooLarge:
            await incident(message, "size_limit")
            await message.answer(ui("size", await locale(message.from_user.id)), parse_mode=None)
            return
        except Exception:
            await incident(message, "download_failed")
            logger.warning("Failed to download voice: telegram_message_id=%s", message.message_id)
            await message.answer(
                ui("download", await locale(message.from_user.id)), parse_mode=None
            )
            return
        if not audio_bytes:
            await incident(message, "empty_audio")
            await message.answer(
                ui("no_audio", await locale(message.from_user.id)), parse_mode=None
            )
            return
        try:
            async with record_voice_action(message.bot, message.chat.id):
                process = getattr(actions, 'process_with_duration', None) or actions.process
                duration = (
                    {"duration_seconds": max(1, message.voice.duration)}
                    if getattr(actions, "process_with_duration", None)
                    else {}
                )
                voice = await process(
                    message.from_user.id,
                    message.from_user.username,
                    message.chat.id,
                    message.message_id,
                    message.voice.file_id,
                    audio_bytes,
                    **duration,
                )
                if voice is not None and voice.status != "confirmed":
                    async with voice_cleanup(actions, message.from_user.id):
                        await present(message, voice, message.from_user.id)
        except ActiveVoiceJobError:
            await incident(message, "active_job")
            await message.answer(ui("active", await locale(message.from_user.id)), parse_mode=None)
            try:
                await present(
                    message, await actions.load(message.from_user.id, None), message.from_user.id
                )
            except (ASRError, StorageError, LLMError) as error:
                await failure(message, error)
        except (ASRError, StorageError, LLMError, InputTooLongError, EmptyVoiceTextError) as error:
            await failure(message, error)
        except Exception:
            await incident(message, "processing_failed")
            raise

    async def retry_voice(callback: CallbackQuery, message: Message, job_id: int, revision: int):
        uid = callback.from_user.id
        lang = await locale(uid)
        if not getattr(actions, "retries", None) or uid != message.chat.id:
            return
        choices = await actions.retries(uid, job_id=job_id)
        if not choices or choices[0].revision != revision:
            await message.answer(ui("retry_stale", lang), parse_mode=None)
            return
        choice = choices[0]
        audio = b""
        if not choice.has_text:
            try:
                with _LimitedBuffer() as buffer:
                    await message.bot.download(choice.file_id, destination=buffer)
                    audio = buffer.getvalue()
                    if not audio:
                        raise ValueError("Empty voice file.")
            except Exception:
                await incident(message, "download_failed", user_id=uid, job_id=job_id)
                await message.answer(ui("retry_download", lang), parse_mode=None)
                return
        async with record_voice_action(message.bot, uid):
            try:
                voice = await actions.process(
                    uid, callback.from_user.username, uid, message.message_id, choice.file_id,
                    audio, duration_seconds=choice.duration, retry_of=choice,
                )
                if voice is None:
                    await message.answer(ui("retry_stale", lang), parse_mode=None)
                    return
                await _remove_markup(message)
                async with voice_cleanup(actions, uid):
                    await present(message, voice, uid)
            except ActiveVoiceJobError:
                await message.answer(ui("active", lang), parse_mode=None)
            except (LLMError, ASRError) as error:
                await failure(message, error, user_id=uid)

    @router.callback_query(F.data.startswith("voice:"))
    async def handle_voice_callback(callback: CallbackQuery) -> None:
        # Acknowledgement must not sit behind ASR polling or LLM generation.
        try:
            await callback.answer()
        except TelegramAPIError:
            logger.warning("Failed to acknowledge voice callback")
        if not isinstance(callback.message, Message) or callback.data is None:
            return
        message = callback.message
        if actions is None:
            await not_connected(message)
            return
        parts = callback.data.split(":")
        if len(parts) not in {3, 4}:
            return
        action = parts[1]
        try:
            job_id = int(parts[2])
            revision = int(parts[3]) if len(parts) == 4 else 0
        except ValueError:
            return
        if job_id <= 0 or revision < 0:
            return
        try:
            if action == "retry":
                await retry_voice(callback, message, job_id, revision)
                return
            if action == "check":
                await present(
                    message,
                    await actions.load(callback.from_user.id, job_id),
                    callback.from_user.id,
                )
                return
            if action == "edit":
                voice = await actions.request_edit(callback.from_user.id, job_id, revision)
                if voice is not None:
                    await _remove_markup(message)
                    await present(message, voice, callback.from_user.id)
                    return
            elif action == "cancel":
                if await actions.cancel(callback.from_user.id, job_id, revision):
                    await _remove_markup(message)
                    await message.edit_text(
                        ui("cancelled", await locale(callback.from_user.id)),
                        parse_mode=None,
                        reply_markup=None,
                    )
                    return
            elif action in {"confirm", "recover"}:

                async def accepted() -> None:
                    await _remove_markup(message)
                    try:
                        await message.edit_text(
                            ui("submitted", await locale(callback.from_user.id)),
                            parse_mode=None,
                            reply_markup=None,
                        )
                    except TelegramAPIError:
                        logger.warning("Failed to close voice card: job_id=%s", job_id)

                async with record_voice_action(message.bot, message.chat.id):
                    guarded = getattr(actions, "confirm_with_cleanup", None)
                    if guarded is not None:
                        result = await guarded(
                            callback.from_user.id, job_id, revision, action == "recover", accepted
                        )
                    else:
                        result = await actions.confirm(
                            callback.from_user.id, job_id, revision, action == "recover"
                        )
                    if result is not None:
                        if action == "confirm" and guarded is None:
                            await _remove_markup(message)
                            try:
                                await message.edit_text(
                                    ui("submitted", await locale(callback.from_user.id)),
                                    parse_mode=None,
                                    reply_markup=None,
                                )
                            except TelegramAPIError:
                                logger.warning("Failed to close voice card: job_id=%s", job_id)
                        await _send_voice_reply(
                            message,
                            callback.from_user.id,
                            result,
                            actions,
                            confirm_reply_sent,
                            mini_app_url,
                            speech_actions,
                            notice_actions,
                            observability_factory,
                        )
                        return
            else:
                return
        except (InputTooLongError, EmptyVoiceTextError, LLMError, ASRError, StorageError) as error:
            await failure(message, error, user_id=callback.from_user.id, job_id=job_id)
            return
        return

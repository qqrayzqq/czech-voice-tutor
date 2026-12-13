"""Shared presentation for replies to typed and confirmed spoken input."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from aiogram.types import BufferedInputFile, Chat, Message

from czech_tutor.telegram.chat_actions import chat_action
from czech_tutor.telegram.general_feedback import feedback_keyboard, feedback_text
from czech_tutor.telegram.keyboards import build_feedback_keyboard
from czech_tutor.telegram.usage_handlers import limit_text
from czech_tutor.tutor.beta_observability import SessionFactory, record_incident
from czech_tutor.tutor.errors import StorageError, TTSError
from czech_tutor.tutor.feedback_notice import notice_text
from czech_tutor.tutor.schemas import ReplyToSend
from czech_tutor.tutor.speech_service import SpeechAudio, TextReply
from czech_tutor.tutor.speech_uncertainty import uncertainty_notice
from czech_tutor.tutor.usage_policy import UsageLimitError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SpeechActions:
    prepare: Callable[[int, int], Awaitable[SpeechAudio | TextReply | None]]
    complete: Callable[[int, int, str, str, int, int], Awaitable[None]]
    release: Callable[[int, int, str], Awaitable[None]]
    prepare_with_notice: (
        Callable[
            [int, int, Callable[[], Awaitable[None]]],
            Awaitable[SpeechAudio | TextReply | None],
        ]
        | None
    ) = None
    claim_feedback: Callable[[int, str], Awaitable[bool]] | None = None


@dataclass(frozen=True)
class NoticeActions:
    prepare: Callable[[int, int], Awaitable[bool]]
    complete: Callable[[int, int, int], Awaitable[None]]
    may_deliver: Callable[[int, int], Awaitable[bool]] | None = None


async def _may_deliver(actions: NoticeActions | None, user_id: int, reply_id: int) -> bool:
    return (actions is None or actions.may_deliver is None
            or await actions.may_deliver(user_id, reply_id))


async def _send_notice(
    message: Message,
    user_id: int,
    answer: ReplyToSend,
    mini_app_url: str | None,
    actions: NoticeActions | None,
    observability_factory: SessionFactory | None = None,
) -> None:
    text = notice_text(answer)
    if actions is None or text is None:
        return
    try:
        if not await _may_deliver(actions, user_id, answer.reply_id):
            return
        if not await actions.prepare(user_id, answer.reply_id):
            return
        if not await _may_deliver(actions, user_id, answer.reply_id):
            return
        sent = await message.answer(
            text,
            parse_mode=None,
            reply_markup=build_feedback_keyboard(
                mini_app_url,
                answer.reply_id,
                answer.corrections_count,
                answer.has_note,
                advice_count=answer.advice_count,
                language=answer.interface_language,
            ),
        )
        await actions.complete(user_id, answer.reply_id, sent.message_id)
    except Exception:
        # The reserved attempt remains sending if Telegram's result is uncertain.
        # Continue with the main reply; recovery must not duplicate this notice.
        await record_incident(observability_factory, user_id, "delivery", "notice_unknown",
                              reply_id=answer.reply_id)
        logger.warning("Feedback notice delivery incomplete: reply_id=%s", answer.reply_id)


@dataclass(frozen=True)
class DeliveryReceipt:
    chat: Chat
    message_id: int


async def _release_claim(speech: SpeechActions, user_id: int, reply_id: int, token: str) -> None:
    """Drain bounded local cleanup even when the caller receives another cancellation."""
    async def release() -> None:
        async with asyncio.timeout(3):
            await speech.release(user_id, reply_id, token)

    task = asyncio.create_task(release())
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except (StorageError, TimeoutError):
            break
    try:
        task.result()
    except (StorageError, TimeoutError):
        logger.warning("Failed to release speech delivery: reply_id=%s", reply_id)
    if cancelled:
        raise asyncio.CancelledError


async def _prepare_audio(
    message: Message,
    user_id: int,
    answer: ReplyToSend,
    mini_app_url: str,
    speech: SpeechActions,
    notices: NoticeActions | None,
    refresh_action: Callable[[], None],
    observability_factory: SessionFactory | None = None,
) -> tuple[SpeechAudio | TextReply | None, bool]:
    """Overlap notices only after a new committed synthesis reservation; always join them."""
    notice_task: asyncio.Task[None] | None = None
    audio: SpeechAudio | TextReply | None = None

    async def notice_and_resume_status() -> None:
        try:
            await _send_notice(
                message, user_id, answer, mini_app_url, notices, observability_factory,
            )
        finally:
            refresh_action()

    async def on_reserved() -> None:
        nonlocal notice_task
        if notice_task is None:
            notice_task = asyncio.create_task(
                notice_and_resume_status()
            )

    try:
        try:
            if speech.prepare_with_notice is not None:
                audio = await speech.prepare_with_notice(user_id, answer.reply_id, on_reserved)
            else:
                audio = await speech.prepare(user_id, answer.reply_id)
        except (TTSError, StorageError) as error:
            await record_incident(
                observability_factory, user_id, "speech",
                "synthesis_failed" if isinstance(error, TTSError) else "storage_failed",
                outcome="fallback_text", reply_id=answer.reply_id,
            )
            logger.warning(
                "Speech unavailable; delivering saved text: reply_id=%s", answer.reply_id
            )
            audio = TextReply()
        if notice_task is not None:
            await notice_task
        return audio, notice_task is not None
    except BaseException:
        if isinstance(audio, SpeechAudio) and audio.token:
            await _release_claim(speech, user_id, answer.reply_id, audio.token)
        raise
    finally:
        if notice_task is not None:
            if not notice_task.done():
                notice_task.cancel()
            try:
                await notice_task
            except asyncio.CancelledError:
                # Caller cancellation/exception is already propagating; drain the child.
                pass


async def send_tutor_reply(
    message: Message,
    user_id: int,
    answer: ReplyToSend,
    mini_app_url: str | None,
    speech: SpeechActions | None = None,
    notices: NoticeActions | None = None,
    observability_factory: SessionFactory | None = None,
) -> Message | DeliveryReceipt | None:
    if not await _may_deliver(notices, user_id, answer.reply_id):
        return None
    audio: SpeechAudio | TextReply | None = TextReply()
    voice_sent = False
    main_send_started = False
    try:
        notice_started = False
        uncertainty_only = (answer.has_uncertain_speech
                            and not answer.corrections_count and not answer.advice_count)
        # Voice output requires a working route to its exact readable transcript.
        if speech is not None and mini_app_url:
            async with chat_action(message.bot, message.chat.id) as refresh_action:
                if not await _may_deliver(notices, user_id, answer.reply_id):
                    return None
                audio, notice_started = await _prepare_audio(
                    message, user_id, answer, mini_app_url, speech, notices, refresh_action,
                    observability_factory,
                )
        if audio is None:
            return None
        if not await _may_deliver(notices, user_id, answer.reply_id):
            return None
        if isinstance(audio, TextReply):
            if not notice_started:
                await _send_notice(
                    message, user_id, answer, mini_app_url, notices, observability_factory,
                )
            text = answer.reply_cs
            if answer.practice_instruction:
                text = answer.practice_instruction + "\n\n" + text
            if uncertainty_only:
                text += "\n\n" + uncertainty_notice(answer.interface_language)
            if audio.reason is not None:
                await record_incident(observability_factory, user_id, "speech", "quota_fallback",
                                      outcome="fallback_text", reply_id=answer.reply_id)
                try:
                    locale = answer.interface_language
                    text_notice = limit_text(UsageLimitError(audio.reason), locale)
                    keyboard = None
                    if speech is not None and speech.claim_feedback is not None and mini_app_url:
                        try:
                            async with asyncio.timeout(1):
                                requested = await speech.claim_feedback(user_id, audio.reason)
                        except Exception:
                            logger.warning('Failed to claim speech quota feedback invitation')
                            requested = False
                        if requested:
                            text_notice += '\n\n' + feedback_text(locale)
                            keyboard = feedback_keyboard(
                                mini_app_url, locale, include_practice=True,
                            )
                    if not await _may_deliver(notices, user_id, answer.reply_id):
                        return None
                    await message.answer(text_notice, parse_mode=None, reply_markup=keyboard)
                except Exception:
                    logger.warning('Failed to send speech fallback notice')
            if not await _may_deliver(notices, user_id, answer.reply_id):
                return None
            main_send_started = True
            sent = await message.answer(
                text,
                parse_mode=None,
                reply_markup=build_feedback_keyboard(
                    mini_app_url,
                    answer.reply_id,
                    answer.corrections_count,
                    answer.has_note,
                    advice_count=answer.advice_count,
                    has_uncertain_speech=uncertainty_only,
                    language=answer.interface_language,
                )
                if (
                    notices is None
                    or uncertainty_only
                    or (answer.has_note and not answer.corrections_count
                        and not answer.advice_count)
                )
                else None,
            )
            return sent
        if audio.sent_chat_id is not None and audio.sent_message_id is not None:
            voice_sent = True
            return DeliveryReceipt(
                Chat(id=audio.sent_chat_id, type="private"), audio.sent_message_id,
            )
        assert speech is not None
        if not notice_started:
            await _send_notice(
                message, user_id, answer, mini_app_url, notices, observability_factory,
            )
        if not audio.file_id and not audio.mp3:
            raise TTSError("Saved audio is empty.")
        async with chat_action(message.bot, message.chat.id, action="upload_voice"):
            if not await _may_deliver(notices, user_id, answer.reply_id):
                return None
            main_send_started = True
            caption = "\n\n".join(filter(None, (
                answer.practice_instruction,
                uncertainty_notice(answer.interface_language) if uncertainty_only else None,
            )))
            sent = await message.answer_voice(
                voice=audio.file_id or BufferedInputFile(audio.mp3, filename="reply.mp3"),
                **({"caption": caption, "parse_mode": None} if caption else {}),
                reply_markup=build_feedback_keyboard(
                    mini_app_url,
                    answer.reply_id,
                    answer.corrections_count,
                    answer.has_note,
                    include_reply=True,
                    has_uncertain_speech=uncertainty_only,
                    advice_count=answer.advice_count,
                    language=answer.interface_language,
                ),
            )
            voice_sent = True
        if sent.voice is not None:
            try:
                await speech.complete(
                    user_id,
                    answer.reply_id,
                    audio.token,
                    sent.voice.file_id,
                    sent.chat.id,
                    sent.message_id,
                )
            except StorageError:
                # Do not resend an already sent Telegram message to repair a DB write.
                await record_incident(observability_factory, user_id, "delivery",
                                      "speech_receipt_unknown", reply_id=answer.reply_id,
                                      telegram_message_id=sent.message_id)
                logger.warning("Speech delivery recording failed: reply_id=%s", answer.reply_id)
        return sent
    except Exception:
        if main_send_started and not voice_sent:
            await record_incident(observability_factory, user_id, "delivery", "send_unknown",
                                  reply_id=answer.reply_id)
        raise
    finally:
        if isinstance(audio, SpeechAudio) and audio.token and not voice_sent and speech is not None:
            await _release_claim(speech, user_id, answer.reply_id, audio.token)

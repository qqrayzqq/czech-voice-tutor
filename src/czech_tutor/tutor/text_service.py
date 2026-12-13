import asyncio
import logging

import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.integrations.openai_chat import generate_reply
from czech_tutor.persistence.access import was_deleted_input
from czech_tutor.persistence.conversations import get_or_create_conversation
from czech_tutor.persistence.history import get_latest_clarification, get_recent_turns
from czech_tutor.persistence.messages import (
    get_tutor_reply,
    mark_generation_failed,
    reserve_user_message,
    supersede_clarification,
)
from czech_tutor.persistence.models import User
from czech_tutor.persistence.users import upsert_user
from czech_tutor.persistence.voice_jobs import abandon_clarification_draft, find_voice_edit
from czech_tutor.tutor.context import PracticeContext, trim_history
from czech_tutor.tutor.conversation_context import load_conversation_context
from czech_tutor.tutor.errors import InputTooLongError, LLMError, StalePracticeError, StorageError
from czech_tutor.tutor.exercise import historical_input, prepare_exercise_input
from czech_tutor.tutor.metered_generation import generate_metered_reply
from czech_tutor.tutor.prompts import build_system_prompt
from czech_tutor.tutor.reply_quality import enforce_reply_quality
from czech_tutor.tutor.reply_storage_service import reply_storage
from czech_tutor.tutor.schemas import ReplyToSend
from czech_tutor.tutor.text_delivery import can_deliver_reply
from czech_tutor.tutor.usage_policy import UsageLimitError
from czech_tutor.tutor.usage_service import UsageGuard

logger = logging.getLogger(__name__)
MAX_INPUT_CHARS = 2000


async def process_text_message(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    api_key: str,
    telegram_user_id: int,
    username: str | None,
    telegram_chat_id: int,
    telegram_message_id: int,
    text: str,
    *,
    usage_guard: UsageGuard | None = None,
    context_memory: bool = False,
    practice_context: PracticeContext | None = None,
) -> ReplyToSend | None:
    """Generate and save a reply for one previously unreserved Telegram input.

    Input longer than MAX_INPUT_CHARS raises InputTooLongError before opening
    a database transaction or calling the LLM. All Python string characters,
    including spaces and newlines, count toward the limit; input is not trimmed.

    The Telegram handler is responsible for access checks. The first short
    transaction prepares the user, conversation, reservation, and history,
    and copies the learner's saved level and answer length into plain values.
    Only a committed new reservation may proceed to generation; a conflict on
    (telegram_chat_id, telegram_message_id) returns None without loading
    history, calling the LLM, or saving or returning a reply. Existing inputs
    are skipped in processing, completed, and failed states alike.

    The prompt uses that preference snapshot; no ORM attribute access is
    needed after the initial transaction. Generation runs outside database
    transactions. An LLMError triggers a
    separate transaction to mark the input failed before the error propagates.
    The storage service saves the reply and completed status, retrying only
    recognized connection failures without regenerating the reply. ReplyToSend
    therefore describes a saved reply, not confirmed Telegram delivery;
    sending and recording delivery belong to the caller.

    This workflow does not retry failed inputs, recover stuck processing
    inputs, or resend saved replies. A save failure or interrupted task may
    leave a committed reservation processing. Database failures are exposed
    as StorageError, and reply validation failures during saving are wrapped
    in StorageError as well.
    """
    if len(text) > MAX_INPUT_CHARS:
        raise InputTooLongError(max_chars=MAX_INPUT_CHARS)

    clarification = None
    memory_json = None
    try:
        async with session_factory.begin() as session:
            learner: User = await upsert_user(session, telegram_user_id, username)
            if usage_guard is not None and await was_deleted_input(
                session, telegram_chat_id, telegram_message_id
            ):
                return None
            # Both routes serialize on the same user row. A consumed edit can
            # never also become an ordinary paid conversation input.
            if await find_voice_edit(session, telegram_chat_id, telegram_message_id) is not None:
                return None
            language_level: str | None = learner.language_level
            answer_length: str = learner.answer_length
            interface_language = getattr(learner, "interface_language", None) or "ru"
            conversation = await get_or_create_conversation(session, telegram_user_id)
            reset_after_id = conversation.history_reset_after_id
            if practice_context is not None and (
                telegram_message_id >= 0
                or telegram_chat_id != telegram_user_id
                or practice_context.telegram_user_id != telegram_user_id
                or (practice_context.conversation_id is not None
                    and practice_context.conversation_id != conversation.id)
                or practice_context.reset_after_id != conversation.history_reset_after_id
            ):
                raise StalePracticeError("Prepared practice context is no longer current.")
            message_id = await reserve_user_message(
                session,
                conversation.id,
                telegram_chat_id,
                telegram_message_id,
                text,
            )
            if message_id is not None:
                clarification = await get_latest_clarification(session, conversation.id, message_id)
                conversation_id = conversation.id
                await abandon_clarification_draft(session, telegram_user_id)
                if context_memory:
                    context = await load_conversation_context(
                        session, conversation, message_id, query_text=text,
                    )
                    history_texts = context.history
                    memory_json = context.memory
                    latest_reply_id = context.latest_reply_id
                else:
                    turns = await get_recent_turns(session, conversation.id, message_id)
                    history_texts = [
                        (
                            historical_input(user.text, getattr(user, "telegram_message_id", None)),
                            assistant.text,
                        )
                        for user, assistant in turns
                    ]
                    latest_reply_id = turns[-1][1].id if turns else 0
                replacement_target_id = (
                    clarification[0]
                    if clarification is not None
                    else latest_reply_id
                )
    except SQLAlchemyError as error:
        logger.warning(
            "Failed to prepare conversation: telegram_chat_id=%s telegram_message_id=%s",
            telegram_chat_id,
            telegram_message_id,
        )
        raise StorageError("Failed to prepare the conversation.") from error

    if message_id is None:
        return None

    if clarification is not None:
        history_texts.append(
            (
                "[Previous voice input was unclear; no verified transcript.]",
                clarification[1],
            )
        )
    history = history_texts if context_memory else trim_history(history_texts)
    if not history:
        replacement_target_id = 0
    system_prompt = build_system_prompt(language_level, answer_length, interface_language)
    if clarification is not None:
        system_prompt += (
            "\nPrevious clarification context is the final history pair. Its user text "
            "is a safe placeholder, not learner speech. Treat the current input as a possible "
            "answer to that question. Never reconstruct or grade the missing old transcript. "
            "If the current input resolves the meaning, continue the conversation naturally; "
            "otherwise ask one useful Czech clarification question without grading."
        )

    try:
        result = await generate_metered_reply(
            generate_reply, usage_guard, telegram_user_id,
            f"llm:text:{telegram_chat_id}:{telegram_message_id}",
            client, api_key, prepare_exercise_input(text, trusted=practice_context is not None),
            system_prompt, history, feedback_language=interface_language,
            **({"memory_json": memory_json} if memory_json is not None else {}),
        )
    except (LLMError, UsageLimitError, StorageError, SQLAlchemyError, asyncio.CancelledError):
        logger.warning("Failed to generate tutor reply: source_message_id=%s", message_id)
        try:
            async with session_factory.begin() as session:
                await mark_generation_failed(session, message_id)
        except SQLAlchemyError as error:
            logger.warning(
                "Failed to record generation failure: source_message_id=%s",
                message_id,
            )
            raise StorageError("Failed to record generation failure.") from error
        raise

    result = enforce_reply_quality(
        result, text, answer_length=answer_length, language_level=language_level,
    )
    try:
        reply = await reply_storage(
            session_factory, message_id, result, replacement_target_id=replacement_target_id
        )
    except StorageError:
        if usage_guard is not None:
            async with session_factory.begin() as session:
                saved = await get_tutor_reply(session, message_id)
                if saved is None:
                    await mark_generation_failed(session, message_id)
            if saved is None:
                await usage_guard.fail(f'llm:text:{telegram_chat_id}:{telegram_message_id}')
        raise
    if not await can_deliver_reply(
        session_factory, telegram_user_id, reply.id,
        conversation_id=conversation_id, reset_after_id=reset_after_id,
    ):
        return None
    if clarification is not None and result.feedback_status != "clarification":
        try:
            async with session_factory.begin() as session:
                await supersede_clarification(session, conversation_id, clarification[0])
        except SQLAlchemyError as error:
            logger.warning("Failed to withdraw clarified feedback: reply_id=%s", clarification[0])
            raise StorageError("Failed to withdraw clarified feedback.") from error

    return ReplyToSend(
        reply_id=reply.id,
        reply_cs=reply.text,
        corrections_count=sum(c.kind == "error" for c in result.corrections)
        + int(bool(result.diacritics)),
        advice_count=sum(c.kind == "advice" for c in result.corrections),
        feedback_status=result.feedback_status,
        feedback_language=interface_language,
        interface_language=interface_language,
        has_note=bool(reply.note_ru and reply.note_ru.strip()),
    )

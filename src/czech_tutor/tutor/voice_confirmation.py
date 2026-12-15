"""Explicit confirmation and recoverable delivery of a saved voice reply."""

import json
import logging
import unicodedata
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
from sqlalchemy import func, or_, select, true, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from czech_tutor.integrations.openai_chat import generate_reply
from czech_tutor.persistence import voice_jobs as jobs
from czech_tutor.persistence.conversations import get_or_create_conversation
from czech_tutor.persistence.history import get_latest_clarification, get_recent_turns
from czech_tutor.persistence.memory import invalidate_conversation_memory
from czech_tutor.persistence.messages import (
    get_tutor_reply,
    mark_generation_failed,
    reserve_user_message,
    supersede_source_feedback,
)
from czech_tutor.persistence.models import Conversation, Message, MessageCorrection, User, VoiceJob
from czech_tutor.persistence.users import get_user
from czech_tutor.tutor.context import trim_history
from czech_tutor.tutor.conversation_context import history_for_turns, load_conversation_context
from czech_tutor.tutor.errors import InputTooLongError, LLMError, StorageError
from czech_tutor.tutor.exercise import prepare_exercise_input
from czech_tutor.tutor.fact_guard import grounded_reply
from czech_tutor.tutor.metered_generation import generate_metered_reply
from czech_tutor.tutor.prompts import EDUCATIONAL_GRAMMAR_CHECK, build_system_prompt
from czech_tutor.tutor.reply_quality import enforce_reply_quality
from czech_tutor.tutor.reply_storage_service import reply_storage
from czech_tutor.tutor.schemas import ReplyToSend, TutorReply, clean_tutor_reply
from czech_tutor.tutor.speech_uncertainty import describe_speech_uncertainty
from czech_tutor.tutor.spoken_numbers import blames_hidden_numeral, spoken_count_edit
from czech_tutor.tutor.usage_policy import UsageLimitError
from czech_tutor.tutor.usage_service import UsageGuard
from czech_tutor.tutor.voice_feedback import filter_uncertain_voice_edits
from czech_tutor.tutor.voice_schemas import (
    MAX_VOICE_TEXT_CHARS,
    EmptyVoiceTextError,
    VoiceInput,
    VoiceReply,
)

logger = logging.getLogger(__name__)
SessionFactory = async_sessionmaker[AsyncSession]
_SPOKEN_COUNTS = (
    "\nFor a real grammar correction involving a spoken count, include the count and noun "
    "in original exactly as transcribed. In corrected spell the count in natural Czech "
    "words for that case and gender (2 jízdenka → dvě jízdenky). Digits alone are never "
    "an error or evidence of which numeral ending the learner pronounced. Keep codes, "
    "identifiers and exact quotations literal. Focus on the noun ending, never blame the "
    "numeral. Locate a gap by clear adjacent words."
)

AUTO_VOICE_INSTRUCTIONS = (
    "\n\nVOICE INPUT: This is an unconfirmed ASR transcript, not a verified learner quote. "
    "Use the previous clarification question and ASR metadata as context, not proof. "
    "When present, low_confidence_words_1based lists up to twelve doubtful words counted "
    "from one in the whitespace-separated transcript. A missing flag is not proof of accuracy. "
    "Never correct a flagged word or infer a missing word immediately beside it. "
    "A damaged speaker or reporting verb also makes dependent pronouns, changes of time "
    "and attribution unreliable. Keep the last clear event intact. Ask who does what "
    "to whom without guessing a change of plans. Do not grade that broken link. "
    "Treat garbled syllables, merged words, homophones and ASR sentence boundaries "
    "as transcription risks, not proof of learner errors. Preserve independent edits. "
    "Do not turn uncertain speech into a polished quotation, even as optional advice. "
    "A doubtful word left unchanged inside a wider fragment does not invalidate an "
    "independent clear grammar fix elsewhere in that fragment. "
    "First identify the learner's main intent from the whole turn and the preceding exchange. "
    "One doubtful word, ASR punctuation, or a low minimum confidence does not invalidate "
    "the rest. When the main intent is recoverable, answer the clear part and assess all "
    "clearly heard Czech clauses as evaluated, skipping doubtful fragments. If a detail "
    "matters, ask only about that detail while continuing the exchange. "
    "Never build a story, joke or suggestion around a flagged content word. If it is "
    "central to the offer, time or object, ask a short specific question about that slot "
    "without assuming the word or guessing a replacement. "
    "Only if the core intent cannot be recovered, return feedback_status=clarification, "
    "empty corrections and diacritics, empty note_ru, and one natural Czech clarification "
    "question in reply_cs about the specific missing detail. "
    "Do not reconstruct Czech by translating a potentially wrong "
    "Russian/Ukrainian transcript. A clear Russian/Ukrainian question about Czech is valid. "
    "A recoverable Czech grammar error is not by itself a transcription failure. "
    "Do not praise or grade uncertain speech. Never grade ASR punctuation, accents, spelling "
    "or infer pronunciation. If the learner says you misheard them, set replaces_previous=true. "
    "Do not quote uncertain previous speech as an established fact."
) + _SPOKEN_COUNTS + "\n\n" + EDUCATIONAL_GRAMMAR_CHECK

VOICE_INSTRUCTIONS = (
    "\n\nVOICE INPUT: The latest text is a learner-confirmed speech transcript, possibly "
    "manually edited. Assess only clear grammar or word-choice errors. Spelling, casing, "
    "punctuation and accent marks were produced by ASR: never grade them as learner mistakes "
    "in any field; return diacritics=[]. Do not infer pronunciation quality or blame the "
    "learner for transcription artifacts. Respond conversationally to the confirmed meaning."
) + _SPOKEN_COUNTS + "\n\n" + EDUCATIONAL_GRAMMAR_CHECK


def _letters(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if c.isalnum())


def _clean_voice_reply(result: TutorReply, transcript: str) -> TutorReply:
    corrections = []
    for edit in result.corrections:
        if _letters(edit.original) == _letters(edit.corrected):
            continue
        normalized = spoken_count_edit(edit, transcript, result.feedback_language)
        if normalized is not None:
            corrections.append(normalized)
    normalized_reply = result.model_copy(update={"diacritics": [], "corrections": corrections})
    cleaned = clean_tutor_reply(normalized_reply, transcript)
    for edit in cleaned.corrections:
        if blames_hidden_numeral(cleaned.reply_cs, edit):
            return cleaned.model_copy(update={
                "reply_cs": f"Řekni „{edit.corrected}“. Zkusíš celou větu ještě jednou?",
                "note_ru": "",
            })
    return cleaned


async def _claim_saved_reply(
    session_factory: SessionFactory, user_id: int, job_id: int
) -> VoiceReply | None:
    async with session_factory.begin() as session:
        job = await jobs.get_voice_job(session, job_id, lock=True)
        return await _claim_saved_reply_in_session(session, user_id, job)


async def _claim_saved_reply_in_session(
    session: AsyncSession, user_id: int, job: VoiceJob | None
) -> VoiceReply | None:
    """Claim delivery using the caller's locked job and transaction."""
    if (
        job is None
        or job.telegram_user_id != user_id
        or not job.source_message_id
        or job.failure_reason == "context_reset"
    ):
        return None
    source = aliased(Message)
    counts = (
        select(
            func.count().filter(MessageCorrection.kind == "error").label("errors"),
            func.count().filter(MessageCorrection.kind == "advice").label("advice"),
        )
        .where(MessageCorrection.message_id == job.source_message_id)
        .subquery()
    )
    result = await session.execute(
        select(Message, User.interface_language, counts.c.errors, counts.c.advice, source.text)
        .select_from(Message)
        .outerjoin(User, User.telegram_user_id == user_id)
        .join(counts, true())
        .join(source, source.id == Message.reply_to_message_id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.reply_to_message_id == job.source_message_id,
               Message.role == 'assistant', source.role == 'user',
               source.conversation_id == Message.conversation_id,
               Conversation.telegram_user_id == user_id,
               source.id > Conversation.history_reset_after_id)
    )
    saved_reply = result.one_or_none()
    if saved_reply is None:
        return None
    saved, locale, corrections_count, advice_count, source_text = saved_reply
    if saved.telegram_message_id is not None:
        return None
    now = datetime.now(UTC)
    token = uuid4().hex
    claimed = await session.execute(
        update(VoiceJob)
        .where(
            VoiceJob.id == job.id,
            or_(VoiceJob.delivery_lease_until.is_(None), VoiceJob.delivery_lease_until < now),
        )
        .values(delivery_token=token, delivery_lease_until=now + timedelta(seconds=90))
        .returning(VoiceJob.id)
        .execution_options(synchronize_session=False)
    )
    if claimed.scalar_one_or_none() is None:
        return None
    locale = locale or "ru"
    fallback = None
    if job.status == "awaiting_edit" and job.failure_reason == "clarification":
        fallback = VoiceInput(
            job.id,
            job.status,
            job.transcript,
            job.revision,
            failure_reason=job.failure_reason,
            card_message_id=job.card_message_id,
            interface_language=locale,
            clarification_count=job.clarification_count,
        )
    uncertainty = describe_speech_uncertainty(
        source_text, job.transcript, job.confirmed_text, job.asr_metadata, job.status,
    ) if saved.feedback_status != 'superseded' else None
    return VoiceReply(
        job.id,
        token,
        ReplyToSend(
            reply_id=saved.id,
            reply_cs=saved.text,
            corrections_count=corrections_count,
            advice_count=advice_count,
            feedback_status=saved.feedback_status,
            feedback_language=saved.feedback_language,
            interface_language=locale,
            has_note=bool(saved.note_ru and saved.note_ru.strip()),
            has_uncertain_speech=bool(uncertainty and uncertainty.needs_notice),
        ),
        job.revision,
        fallback_input=fallback,
    )


async def confirm_voice_input(
    session_factory: SessionFactory,
    client: httpx.AsyncClient,
    openai_api_key: str,
    telegram_user_id: int,
    job_id: int,
    revision: int = 0,
    recover: bool = False,
    *,
    automatic: bool = False,
    on_accepted: Callable[[], Awaitable[None]] | None = None,
    usage_guard: UsageGuard | None = None,
    context_memory: bool = False,
) -> VoiceReply | None:
    """Generate only after one CAS confirmation; recovery reads an existing reply."""
    memory_json = None
    try:
        if recover:
            return await _claim_saved_reply(session_factory, telegram_user_id, job_id)
        async with session_factory.begin() as session:
            learner = await get_user(session, telegram_user_id, lock=True)
            await jobs.expire_voice_jobs(session, telegram_user_id)
            job = await jobs.get_voice_job(session, job_id, lock=True)
            if (
                job is not None
                and job.telegram_user_id == telegram_user_id
                and job.status == "awaiting_edit"
                and job.failure_reason == "clarification"
                and job.revision == revision
                and not automatic
            ):
                job.status = "awaiting_confirmation"
                await session.flush()
            if (
                job is None
                or job.telegram_user_id != telegram_user_id
                or job.status != "awaiting_confirmation"
                or job.revision != revision
            ):
                return None
            final_text = (
                job.confirmed_text if job.confirmed_text is not None else job.transcript or ""
            ).strip()
            if not final_text:
                raise EmptyVoiceTextError("Confirmed voice text cannot be empty.")
            if len(final_text) > MAX_VOICE_TEXT_CHARS:
                raise InputTooLongError(MAX_VOICE_TEXT_CHARS)
            previously_assessed = job.source_message_id is not None
            if not await jobs.confirm_voice_job(
                session, job_id, None if automatic else final_text, revision=revision
            ):
                return None
            level = learner.language_level if learner else None
            length = learner.answer_length if learner else "short"
            locale = learner.interface_language if learner else "ru"
            metadata = job.asr_metadata
            original_asr = final_text == (job.transcript or "").strip()
            old_source_id = job.source_message_id

            conversation = await get_or_create_conversation(session, telegram_user_id)
            source_id = await reserve_user_message(
                session,
                conversation.id,
                job.telegram_chat_id,
                job.telegram_message_id,
                final_text,
                input_revision=revision if previously_assessed else 0,
            )
            if source_id is None:
                raise StorageError("Voice source message was already reserved.")
            if previously_assessed and old_source_id:
                # The confirmed correction withdraws the disputed assessment in
                # the same transaction as confirmation. Recovery may skip the
                # later delivery transaction, so it must not own this invariant.
                await supersede_source_feedback(session, conversation.id, old_source_id)
            clarification = await get_latest_clarification(session, conversation.id, source_id)
            previous_reply = await session.get(Message, clarification[0]) if clarification else None
            previous_job = None
            if previous_reply is not None:
                previous = await session.execute(
                    select(VoiceJob).where(
                        VoiceJob.source_message_id == previous_reply.reply_to_message_id,
                        VoiceJob.telegram_user_id == telegram_user_id,
                    )
                )
                previous_job = previous.scalar_one_or_none()
            continuing_clarification = previous_reply is not None
            clarification_count = (
                previous_job.clarification_count if previous_job else int(continuing_clarification)
            )
            clarification_question = clarification[1] if clarification else ""
            job.source_message_id = source_id
            job.failure_reason = None
            job.delivery_token = None
            job.delivery_lease_until = None
            if context_memory:
                context = await load_conversation_context(
                    session, conversation, source_id, query_text=final_text,
                )
                history = context.history
                memory_json = context.memory
                latest_reply_id = context.latest_reply_id
            else:
                turns = await get_recent_turns(session, conversation.id, source_id)
                history, _ = await history_for_turns(session, telegram_user_id, turns)
                history = trim_history(history)
                latest_reply_id = turns[-1][1].id if turns else 0
            replacement_target_id = (
                clarification[0] if clarification else latest_reply_id
            )
        if on_accepted is not None:
            try:
                await on_accepted()
            except Exception:
                logger.warning("Voice card cleanup failed: job_id=%s", job_id)
        instructions = AUTO_VOICE_INSTRUCTIONS if automatic else VOICE_INSTRUCTIONS
        if automatic and original_asr and metadata:
            instructions += "\nASR metadata (uncertain evidence): " + json.dumps(metadata)
        if clarification_question:
            history.append(
                (
                    "[Previous voice input was unclear; no verified transcript.]",
                    clarification_question,
                )
            )
            instructions += (
                "\nThe final history pair contains the previous clarification question and a safe "
                "placeholder, not verified learner speech. The latest input may answer it."
            )
        try:
            usage_key = f"llm:voice:{job_id}:{revision if previously_assessed else 0}"
            result = await generate_metered_reply(
                generate_reply,
                usage_guard,
                telegram_user_id,
                usage_key,
                client=client,
                api_key=openai_api_key,
                user_text=prepare_exercise_input(final_text),
                system_prompt=build_system_prompt(level, length, locale) + instructions,
                history=history,
                feedback_language=locale,
                **({"memory_json": memory_json} if memory_json is not None else {}),
            )
        except (LLMError, UsageLimitError):
            async with session_factory.begin() as session:
                await mark_generation_failed(session, source_id)
                await session.execute(
                    update(VoiceJob)
                    .where(
                        VoiceJob.id == job_id,
                        VoiceJob.failure_reason.is_distinct_from("context_reset"),
                    )
                    .values(failure_reason="generation_failed")
                )
            raise
        result = _clean_voice_reply(result, final_text)
        if automatic and original_asr:
            result = filter_uncertain_voice_edits(result, final_text, metadata)
        result = enforce_reply_quality(
            result, final_text, answer_length=length, language_level=level, voice=True,
        )
        result = grounded_reply(result, final_text, history)
        if not automatic and previously_assessed:
            result = result.model_copy(update={"replaces_previous": False})
        try:
            await reply_storage(
                session_factory, source_id, result, replacement_target_id=replacement_target_id
            )
        except StorageError:
            if usage_guard is not None:
                # A lost commit response may conceal a saved reply. Preserve its quota.
                async with session_factory.begin() as session:
                    saved = await get_tutor_reply(session, source_id)
                    if saved is None:
                        await mark_generation_failed(session, source_id)
                        await session.execute(
                            update(VoiceJob)
                            .where(
                                VoiceJob.id == job_id,
                                VoiceJob.failure_reason.is_distinct_from("context_reset"),
                            )
                            .values(failure_reason="generation_failed")
                        )
                if saved is None:
                    await usage_guard.fail(usage_key)
            raise
        async with session_factory.begin() as session:
            if continuing_clarification or previously_assessed:
                # Match reset/delete and text repair lock ordering before withdrawing sources.
                await get_user(session, telegram_user_id, lock=True)
                await session.execute(
                    select(Conversation.id)
                    .where(Conversation.id == conversation.id,
                           Conversation.telegram_user_id == telegram_user_id)
                    .with_for_update()
                )
            current = await jobs.get_voice_job(session, job_id, lock=True)
            if current is None or current.failure_reason == "context_reset":
                return None
            if result.feedback_status == "clarification":
                current.clarification_count = clarification_count + 1
                if current.clarification_count >= 2:
                    current.status = "awaiting_edit"
                    current.failure_reason = "clarification"
                    current.revision += 1
                    current.expires_at = datetime.now(UTC) + timedelta(hours=24)
            else:
                current.clarification_count = 0
                withdrawn = False
                # Earlier doubtful ASR is retained only as a technical record.
                if continuing_clarification and previous_reply is not None:
                    changed = await session.execute(
                        update(Message)
                        .where(Message.id == previous_reply.id,
                               Message.conversation_id == conversation.id,
                               Message.role == "assistant",
                               Message.feedback_status != "superseded")
                        .values(feedback_status="superseded")
                    )
                    withdrawn = bool(changed.rowcount)
                if withdrawn:
                    await invalidate_conversation_memory(session, conversation.id)
            return await _claim_saved_reply_in_session(session, telegram_user_id, current)
    except SQLAlchemyError:
        logger.warning("Failed to confirm voice input: job_id=%s", job_id)
        raise StorageError("Failed to confirm voice input.") from None


async def release_voice_reply(
    session_factory: SessionFactory, telegram_user_id: int, job_id: int, delivery_token: str
) -> None:
    """Release only this sender's lease, so an old failure cannot release a new sender."""
    try:
        async with session_factory.begin() as session:
            await session.execute(
                update(VoiceJob)
                .where(
                    VoiceJob.id == job_id,
                    VoiceJob.telegram_user_id == telegram_user_id,
                    VoiceJob.delivery_token == delivery_token,
                )
                .values(delivery_token=None, delivery_lease_until=None)
            )
    except SQLAlchemyError:
        raise StorageError("Failed to release voice reply delivery.") from None

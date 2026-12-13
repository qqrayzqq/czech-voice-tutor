"""Persistent voice input: reserve once, recover ASR, edit, then explicitly confirm."""

import asyncio
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.integrations.soniox import (
    EmptyTranscript,
    SubmissionRejected,
    Transcript,
    TranscriptionFailed,
    TranscriptionPending,
    cleanup_transcription,
    create_transcription_job,
    upload_audio_file,
    wait_for_transcript,
)
from czech_tutor.persistence import voice_jobs as jobs
from czech_tutor.persistence.access import was_deleted_input
from czech_tutor.persistence.messages import get_tutor_reply
from czech_tutor.persistence.models import Message, User, VoiceJob
from czech_tutor.persistence.users import upsert_user
from czech_tutor.tutor.errors import ActiveVoiceJobError, ASRError, InputTooLongError, StorageError
from czech_tutor.tutor.usage_policy import UsageLimitError, UsageRequest
from czech_tutor.tutor.usage_service import UsageGuard
from czech_tutor.tutor.voice_confirmation import (
    confirm_voice_input,  # noqa: F401 -- public service API
    release_voice_reply,  # noqa: F401 -- public service API
)
from czech_tutor.tutor.voice_retry import VoiceRetry, lock_retry
from czech_tutor.tutor.voice_schemas import (
    MAX_VOICE_BYTES,
    MAX_VOICE_SECONDS,
    MAX_VOICE_TEXT_CHARS,
    EmptyVoiceTextError,
    VoiceInput,
    VoiceRecovery,
)

logger = logging.getLogger(__name__)
SessionFactory = async_sessionmaker[AsyncSession]
ASR_POLL_SECONDS = 12
CLEANUP_SECONDS = 3


def _snapshot(job: VoiceJob, *, interface_language: str) -> VoiceInput:
    now = datetime.now(UTC)
    card_lease_until = (
        job.card_lease_until.replace(tzinfo=UTC)
        if (job.card_lease_until and job.card_lease_until.tzinfo is None)
        else job.card_lease_until
    )
    lease_active = bool(card_lease_until and card_lease_until > now)
    return VoiceInput(
        job.id,
        job.status,
        job.confirmed_text if job.confirmed_text is not None else job.transcript,
        job.revision,
        job.failure_reason,
        card_message_id=job.card_message_id,
        clarification_count=job.clarification_count,
        card_lease_active=lease_active,
        interface_language=interface_language,
    )


async def _read(session_factory: SessionFactory, user_id: int, job_id: int) -> VoiceInput | None:
    async with session_factory.begin() as session:
        return await _read_in_session(session, user_id, job_id)


async def _read_in_session(session: AsyncSession, user_id: int, job_id: int) -> VoiceInput | None:
    result = await session.execute(
        select(VoiceJob, User.interface_language)
        .outerjoin(User, User.telegram_user_id == VoiceJob.telegram_user_id)
        .where(VoiceJob.id == job_id, VoiceJob.telegram_user_id == user_id)
    )
    owned = result.one_or_none()
    if owned is None:
        return None
    job, locale = owned
    snapshot = _snapshot(job, interface_language=locale or "ru")
    can_recover = False
    if job.failure_reason == "retried":
        return snapshot
    if job.status in {"confirmed", "awaiting_edit"} and job.source_message_id:
        reply = await get_tutor_reply(session, job.source_message_id)
        can_recover = reply is not None and reply.telegram_message_id is None
        if reply is None:
            source = await session.get(Message, job.source_message_id)
            if source is not None:
                created = (
                    source.created_at.replace(tzinfo=UTC)
                    if (source.created_at.tzinfo is None)
                    else source.created_at
                )
                if source.generation_status == "failed":
                    return replace(snapshot, failure_reason="generation_failed")
                if created < datetime.now(UTC) - timedelta(minutes=2):
                    return replace(snapshot, failure_reason="generation_interrupted")
    return replace(snapshot, can_recover_reply=can_recover)


async def _cleanup_job(
    session_factory: SessionFactory, client: httpx.AsyncClient, api_key: str, job: VoiceJob
) -> None:
    file_id, transcription_id = job.soniox_file_id, job.soniox_transcription_id
    if not transcription_id and job.failure_reason not in {"unused_file", "submission_rejected"}:
        # A missing create response is ambiguous. Never remove a possibly queued file.
        return
    if not await cleanup_transcription(client, api_key, file_id, transcription_id):
        return
    async with session_factory.begin() as session:
        await session.execute(
            update(VoiceJob)
            .where(
                VoiceJob.id == job.id,
                VoiceJob.soniox_file_id == file_id,
                VoiceJob.soniox_transcription_id == transcription_id,
            )
            .values(soniox_file_id=None, soniox_transcription_id=None)
        )


async def cleanup_voice_resources(
    session_factory: SessionFactory,
    client: httpx.AsyncClient,
    api_key: str,
    user_id: int,
    *,
    usage_guard: UsageGuard | None = None,
) -> None:
    """Bounded opportunistic cleanup, including cancelled jobs once Soniox is terminal."""
    try:
        await cancel_unused_voice_reservations(session_factory, user_id, usage_guard=usage_guard)
        async with session_factory.begin() as session:
            candidates = await jobs.get_cleanup_candidates(session, user_id)
        async with asyncio.timeout(CLEANUP_SECONDS):
            for job in candidates:
                await _cleanup_job(session_factory, client, api_key, job)
    except (SQLAlchemyError, TimeoutError):
        # Cleanup cannot undo a successfully saved transcript or local cancellation.
        logger.warning("Failed to record Soniox cleanup: telegram_user_id=%s", user_id)


async def _poll_job(
    session_factory: SessionFactory,
    client: httpx.AsyncClient,
    api_key: str,
    user_id: int,
    job: VoiceJob,
    *,
    defer_cleanup: bool = False,
    usage_guard: UsageGuard | None = None,
) -> VoiceInput | None:
    if not job.soniox_transcription_id:
        return await _read(session_factory, user_id, job.id)
    try:
        async with asyncio.timeout(ASR_POLL_SECONDS):
            transcript = await wait_for_transcript(
                client, api_key, job.soniox_transcription_id, detailed=True
            )
    except (TranscriptionPending, TimeoutError):
        return await _read(session_factory, user_id, job.id)
    except EmptyTranscript:
        transcript = ""
    except TranscriptionFailed:
        async with session_factory.begin() as session:
            await jobs.mark_voice_job_failed(session, job.id)
        await cleanup_voice_resources(
            session_factory, client, api_key, user_id, usage_guard=usage_guard
        )
        return await _read(session_factory, user_id, job.id)
    if usage_guard is not None:
        await usage_guard.settle(
            f"asr:voice:{job.id}", actual_micro=None, external_id=job.soniox_transcription_id
        )
    metadata = transcript.metadata if isinstance(transcript, Transcript) else None
    transcript = transcript.text if isinstance(transcript, Transcript) else transcript
    # A transport/schema error leaves the external ID intact for a safe future read.
    async with session_factory.begin() as session:
        changed = await jobs.save_voice_job_transcript(session, job.id, transcript)
        if changed and metadata is not None:
            await session.execute(
                update(VoiceJob).where(VoiceJob.id == job.id).values(asr_metadata=metadata)
            )
        if changed and (not transcript.strip() or len(transcript) > MAX_VOICE_TEXT_CHARS):
            await session.execute(
                update(VoiceJob)
                .where(
                    VoiceJob.id == job.id,
                    VoiceJob.status == "awaiting_confirmation",
                )
                .values(
                    status="awaiting_edit",
                    revision=VoiceJob.revision + 1,
                    failure_reason="empty" if not transcript.strip() else "too_long",
                )
            )
        if defer_cleanup:
            return await _read_in_session(session, user_id, job.id)
    await cleanup_voice_resources(
        session_factory, client, api_key, user_id, usage_guard=usage_guard
    )
    return await _read(session_factory, user_id, job.id)


async def process_voice_message(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    soniox_api_key: str,
    telegram_user_id: int,
    username: str | None,
    telegram_chat_id: int,
    telegram_message_id: int,
    telegram_file_id: str,
    audio_bytes: bytes,
    *,
    defer_cleanup: bool = False,
    usage_guard: UsageGuard | None = None,
    duration_seconds: int | None = None,
    retry_of: VoiceRetry | None = None,
) -> VoiceInput | None:
    """Only a new committed reservation may upload and create paid ASR work.

    An explicit retry consumes an eligible failed input and reserves a new job.
    A create with an uncertain result is never repeated. Interrupted received reservations
    expire after two minutes, existing ASR jobs after fifteen minutes, and
    confirmation/editing after a day. Expiry and cleanup run on user activity.
    """
    if len(audio_bytes) > MAX_VOICE_BYTES or (
        not audio_bytes and not (retry_of and retry_of.has_text)
    ):
        raise ASRError("Voice audio is empty or exceeds the byte limit.")
    try:
        async with session_factory.begin() as session:
            learner = await upsert_user(session, telegram_user_id, username)
            await jobs.expire_voice_jobs(session, telegram_user_id)
            existing = await jobs.find_voice_job_by_message(
                session, telegram_chat_id, telegram_message_id
            )
            if existing is not None and retry_of:
                return None
            if existing is not None:
                return _snapshot(existing, interface_language=learner.interface_language)
            if usage_guard is not None and (
                not isinstance(duration_seconds, int)
                or isinstance(duration_seconds, bool)
                or not 1 <= duration_seconds <= MAX_VOICE_SECONDS
            ):
                raise ASRError(f"Voice duration must be between 1 and {MAX_VOICE_SECONDS} seconds.")
            previous = None
            if retry_of:
                previous = await lock_retry(session, telegram_user_id, retry_of)
                if (
                    previous is None
                    or telegram_chat_id != telegram_user_id
                    or previous.telegram_file_id != telegram_file_id
                    or previous.duration_seconds != duration_seconds
                    or (previous.status == "confirmed") != retry_of.has_text
                ):
                    return None
            else:
                await jobs.abandon_clarification_draft(session, telegram_user_id)
            active = await jobs.get_active_voice_job(session, telegram_user_id)
            if active is not None:
                raise ActiveVoiceJobError("User already has an active voice job.")
            job_id = await jobs.reserve_voice_job(
                session, telegram_user_id, telegram_chat_id, telegram_message_id, telegram_file_id
            )
            if job_id is not None:
                await session.execute(
                    update(VoiceJob)
                    .where(VoiceJob.id == job_id)
                    .values(duration_seconds=duration_seconds)
                )
                if previous is not None:
                    # Claim the old button and create the new identity atomically.
                    previous.failure_reason = (
                        "unused_file"
                        if previous.failure_reason == "submission_rejected"
                        and previous.soniox_file_id
                        else "retried"
                    )
                    previous.revision += 1
                    if previous.status == "confirmed":
                        current = await jobs.get_voice_job(session, job_id, lock=True)
                        current.status = "awaiting_confirmation"
                        current.expires_at = datetime.now(UTC) + timedelta(days=1)
                        current.transcript = previous.transcript
                        current.confirmed_text = previous.confirmed_text
                        current.asr_metadata = previous.asr_metadata
                        return _snapshot(current, interface_language=learner.interface_language)
        if job_id is None:
            return None
        if usage_guard is not None:
            await cancel_unused_voice_reservations(
                session_factory, telegram_user_id, usage_guard=usage_guard
            )
            try:
                await usage_guard.reserve_many(
                    telegram_user_id,
                    [
                        UsageRequest(f"asr:voice:{job_id}", "asr", duration_seconds),
                        UsageRequest(f"llm:voice:{job_id}:0", "llm"),
                    ],
                )
            except UsageLimitError:
                async with session_factory.begin() as session:
                    await jobs.mark_voice_job_failed(session, job_id, "usage_limit")
                raise
        try:
            file_id = await upload_audio_file(client, soniox_api_key, audio_bytes)
        except (ASRError, asyncio.CancelledError):
            async with session_factory.begin() as session:
                await jobs.mark_voice_job_failed(session, job_id, "upload_failed")
            await cancel_unused_voice_reservations(
                session_factory, telegram_user_id, usage_guard=usage_guard
            )
            raise
        async with session_factory.begin() as session:
            job = await jobs.get_voice_job(session, job_id, lock=True)
            job.soniox_file_id = file_id
            proceed = job.status == "received"
            if not proceed:
                job.failure_reason = "unused_file"
        if not proceed:
            # No create was attempted, so file-only cleanup is safe.
            await cleanup_voice_resources(
                session_factory, client, soniox_api_key, telegram_user_id, usage_guard=usage_guard
            )
            return await _read(session_factory, telegram_user_id, job_id)
        if usage_guard is not None and not await usage_guard.submit(f"asr:voice:{job_id}"):
            return await _read(session_factory, telegram_user_id, job_id)
        try:
            if usage_guard is None:
                transcription_id = await create_transcription_job(client, soniox_api_key, file_id)
            else:
                transcription_id = await create_transcription_job(
                    client, soniox_api_key, file_id, client_reference_id=f"cvt:voice:{job_id}"
                )
        except SubmissionRejected:
            async with session_factory.begin() as session:
                await jobs.mark_voice_job_failed(session, job_id, "submission_rejected")
            if usage_guard is not None:
                await usage_guard.fail(f"asr:voice:{job_id}", known_cost_micro=0)
            await cleanup_voice_resources(
                session_factory, client, soniox_api_key, telegram_user_id, usage_guard=usage_guard
            )
            raise
        except (ASRError, asyncio.CancelledError):
            async with session_factory.begin() as session:
                await jobs.mark_voice_job_failed(session, job_id, "submission_uncertain")
            await cancel_unused_voice_reservations(
                session_factory, telegram_user_id, usage_guard=usage_guard
            )
            raise
        async with session_factory.begin() as session:
            job = await jobs.get_voice_job(session, job_id, lock=True)
            job.soniox_transcription_id = transcription_id
            if job.status == "received":
                job.status = "transcribing"
                job.expires_at = datetime.now(UTC) + timedelta(minutes=15)
            proceed = job.status == "transcribing"
        if proceed:
            return await _poll_job(
                session_factory,
                client,
                soniox_api_key,
                telegram_user_id,
                job,
                defer_cleanup=defer_cleanup,
                usage_guard=usage_guard,
            )
        await cleanup_voice_resources(
            session_factory, client, soniox_api_key, telegram_user_id, usage_guard=usage_guard
        )
        return await _read(session_factory, telegram_user_id, job_id)
    except SQLAlchemyError:
        logger.warning(
            "Voice storage failed: telegram_chat_id=%s telegram_message_id=%s",
            telegram_chat_id,
            telegram_message_id,
        )
        raise StorageError("Failed to store voice input.") from None


async def load_voice_input(
    session_factory: SessionFactory,
    client: httpx.AsyncClient,
    soniox_api_key: str,
    telegram_user_id: int,
    job_id: int | None = None,
    *,
    usage_guard: UsageGuard | None = None,
) -> VoiceInput | None:
    """Recover UI or poll a saved ASR ID; never upload, create or generate."""
    try:
        async with session_factory.begin() as session:
            await jobs.expire_voice_jobs(session, telegram_user_id)
            if job_id is not None:
                job = await jobs.get_voice_job(session, job_id)
            else:
                job = await jobs.get_active_voice_job(session, telegram_user_id)
                if job is None:
                    job = await jobs.get_latest_voice_job(session, telegram_user_id)
            if job is None or job.telegram_user_id != telegram_user_id:
                return None
        await cancel_unused_voice_reservations(
            session_factory, telegram_user_id, usage_guard=usage_guard
        )
        if job.status == "transcribing":
            try:
                state = await _poll_job(
                    session_factory,
                    client,
                    soniox_api_key,
                    telegram_user_id,
                    job,
                    usage_guard=usage_guard,
                )
            except ASRError:
                if job_id is not None:
                    raise
                # An unavailable current ASR must not hide older saved replies.
                state = await _read(session_factory, telegram_user_id, job.id)
        else:
            await cleanup_voice_resources(
                session_factory, client, soniox_api_key, telegram_user_id, usage_guard=usage_guard
            )
            state = await _read(session_factory, telegram_user_id, job.id)
        if job_id is None and state is not None:
            async with session_factory.begin() as session:
                pending = await jobs.get_undelivered_voice_jobs(session, telegram_user_id)
            state = replace(
                state,
                pending_replies=tuple(
                    VoiceRecovery(
                        item.id,
                        item.revision,
                        (item.confirmed_text or item.transcript or "Голосовое")[:32],
                    )
                    for item in pending
                    if item.id != state.job_id
                ),
            )
        return state
    except SQLAlchemyError:
        raise StorageError("Failed to recover voice input.") from None


async def request_voice_edit(
    session_factory: SessionFactory, telegram_user_id: int, job_id: int, revision: int
) -> VoiceInput | None:
    try:
        async with session_factory.begin() as session:
            await jobs.expire_voice_jobs(session, telegram_user_id)
            changed = await jobs.request_voice_edit(session, job_id, telegram_user_id, revision)
            if not changed:
                return None
        return await _read(session_factory, telegram_user_id, job_id)
    except SQLAlchemyError:
        raise StorageError("Failed to request voice editing.") from None


async def submit_voice_edit(
    session_factory: SessionFactory,
    telegram_user_id: int,
    telegram_chat_id: int,
    telegram_message_id: int,
    text: str,
) -> VoiceInput | None:
    """Consume text only in persisted edit mode; deduplicate every consumed message."""
    try:
        validation_error = None
        async with session_factory.begin() as session:
            # Serialize edits and new reservations for the same learner.
            learner = await session.get(User, telegram_user_id, with_for_update=True)
            if learner is None:
                return None
            previous_job = await jobs.find_voice_edit(
                session, telegram_chat_id, telegram_message_id
            )
            if previous_job is not None:
                job = await jobs.get_voice_job(session, previous_job)
                return (
                    _snapshot(job, interface_language=learner.interface_language)
                    if job and job.telegram_user_id == telegram_user_id
                    else None
                )
            await jobs.expire_voice_jobs(session, telegram_user_id)
            job = await jobs.get_active_voice_job(session, telegram_user_id)
            if (
                job is None
                or job.status != "awaiting_edit"
                or job.failure_reason == "clarification"
            ):
                return None
            ordinary = await session.execute(
                select(Message.id).where(
                    Message.telegram_chat_id == telegram_chat_id,
                    Message.telegram_message_id == telegram_message_id,
                )
            )
            if ordinary.scalar_one_or_none() is not None:
                return _snapshot(job, interface_language=learner.interface_language)
            job = await jobs.get_voice_job(session, job.id, lock=True)
            # Journal every consumed edit, even when validation/cancellation wins.
            # Validation errors are raised only after this short transaction commits.
            await jobs.reserve_voice_edit(session, job.id, telegram_chat_id, telegram_message_id)
            clean = text.strip()
            if not clean:
                validation_error = EmptyVoiceTextError("Edited voice text cannot be empty.")
            elif len(clean) > MAX_VOICE_TEXT_CHARS:
                validation_error = InputTooLongError(MAX_VOICE_TEXT_CHARS)
            else:
                await jobs.update_voice_edit(session, job.id, telegram_user_id, clean)
            job_id = job.id
        if validation_error is not None:
            raise validation_error
        return await _read(session_factory, telegram_user_id, job_id)
    except SQLAlchemyError:
        raise StorageError("Failed to store voice editing.") from None


async def cancel_voice_input(
    session_factory: SessionFactory,
    client: httpx.AsyncClient,
    soniox_api_key: str,
    telegram_user_id: int,
    job_id: int,
    revision: int = 0,
    *,
    usage_guard: UsageGuard | None = None,
) -> bool:
    try:
        async with session_factory.begin() as session:
            await jobs.expire_voice_jobs(session, telegram_user_id)
            job = await jobs.get_voice_job(session, job_id, lock=True)
            if job is None or job.telegram_user_id != telegram_user_id or job.revision != revision:
                return False
            changed = await jobs.cancel_voice_job(session, job_id)
        if changed:
            await cleanup_voice_resources(
                session_factory, client, soniox_api_key, telegram_user_id, usage_guard=usage_guard
            )
        return changed
    except SQLAlchemyError:
        raise StorageError("Failed to cancel voice input.") from None


async def cancel_unused_voice_reservations(
    session_factory: SessionFactory,
    user_id: int,
    *,
    usage_guard: UsageGuard | None = None,
) -> None:
    """Refund terminal unserved jobs; never reclaim a paid or uncertain money reserve."""
    if usage_guard is None:
        return
    async with session_factory.begin() as session:
        result = await session.execute(
            select(VoiceJob).where(
                VoiceJob.telegram_user_id == user_id,
                VoiceJob.status.in_(("cancelled", "failed")),
            )
        )
        terminal = []
        for job in result.scalars():
            # Erasure already released unused reservations. It must not reset consumed quota.
            if await was_deleted_input(session, job.telegram_chat_id, job.telegram_message_id):
                continue
            # A reply saved before reset/delivery failure retains consumed resources.
            if job.source_message_id and await get_tutor_reply(session, job.source_message_id):
                continue
            terminal.append((job.id, job.revision))
    for job_id, revision in terminal:
        await usage_guard.cancel(f"llm:voice:{job_id}:0")
        if revision:
            await usage_guard.cancel(f"llm:voice:{job_id}:{revision}")
        await usage_guard.cancel(f"asr:voice:{job_id}")
        await usage_guard.fail(f"asr:voice:{job_id}")

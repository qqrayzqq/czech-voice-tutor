"""Cached, metered recaps with source snapshots and a durable submitted marker."""

import asyncio
import hashlib
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.integrations.openai_chat import PayloadLimitError
from czech_tutor.integrations.practice_recap import (
    RecapSourceValidationError,
    RecapValidationError,
    build_recap_payload,
    generate_practice_recap,
    sanitize_recap_successes,
    validate_recap_sources,
)
from czech_tutor.persistence.models import Conversation, MessageCorrection, User, VoiceJob
from czech_tutor.persistence.models.practice import PracticeSession
from czech_tutor.persistence.models.practice_recap import PracticeRecap
from czech_tutor.tutor.grammar_guard import checked_edit, mixed_scripts, suspect_rule
from czech_tutor.tutor.metered_generation import generate_metered_reply
from czech_tutor.tutor.practice_progress import _turns, load_finished_summary
from czech_tutor.tutor.practice_schemas import PracticeRecapContent, PracticeSummary
from czech_tutor.tutor.practice_voice_evidence import voice_evidence
from czech_tutor.tutor.schemas import Correction
from czech_tutor.tutor.usage_service import UsageGuard
from czech_tutor.tutor.voice_context import context_text

logger = logging.getLogger(__name__)
Sessions = async_sessionmaker[AsyncSession]
_PENDING_WINDOW = timedelta(seconds=20)


@dataclass(frozen=True)
class RecapSnapshot:
    user_id: int
    session_id: int
    conversation_id: int
    reset_after_id: int
    source_ids: tuple[int, ...]
    fingerprint: str
    language: str
    turns: tuple[dict, ...]
    partial: bool


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def _snapshot(
    session: AsyncSession,
    user_id: int,
    session_id: int,
    *,
    lock: bool = False,
) -> RecapSnapshot | None:
    async def one(statement):
        if lock:
            statement = statement.with_for_update()
        return (
            await session.execute(
                statement.execution_options(
                    populate_existing=True,
                )
            )
        ).scalar_one_or_none()

    # Keep the same lock order as goal changes, finishes and history reset.
    user = await one(select(User).where(User.telegram_user_id == user_id))
    if user is None:
        return None
    conversation = await one(select(Conversation).where(Conversation.telegram_user_id == user_id))
    if conversation is None:
        return None
    finished = await one(
        select(PracticeSession).where(
            PracticeSession.id == session_id,
            PracticeSession.telegram_user_id == user_id,
            PracticeSession.conversation_id == conversation.id,
        )
    )
    if finished is None or finished.reset_after_id != conversation.history_reset_after_id:
        return None
    pairs = await _turns(session, conversation, source_ids=finished.source_message_ids)
    if [source.id for source, _ in pairs] != finished.source_message_ids:
        return None
    ids = list(finished.source_message_ids)
    voice_jobs = (
        (
            await session.execute(
                select(VoiceJob)
                .where(VoiceJob.source_message_id.in_(ids))
                .order_by(VoiceJob.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    voice = {job.source_message_id: job for job in voice_jobs}
    correction_rows = (
        (
            await session.execute(
                select(MessageCorrection)
                .where(MessageCorrection.message_id.in_(ids))
                .order_by(MessageCorrection.id)
            )
        )
        .scalars()
        .all()
    )
    corrections: dict[int, list[dict]] = {}
    for row in correction_rows:
        corrections.setdefault(row.message_id, []).append(
            {
                "original": row.original,
                "corrected": row.corrected,
                "explanation": row.explanation_ru,
                "kind": row.kind,
            }
        )
    owned_voice = {
        source.id: job for source, _ in pairs
        if (job := voice.get(source.id)) is not None
        and job.telegram_user_id == user_id
        and job.telegram_chat_id == source.telegram_chat_id == user_id
        and job.telegram_message_id == source.telegram_message_id
        and job.status == "confirmed"
    }
    all_turns = [
        {
            "source_message_id": source.id,
            "user_text": source.text,
            "assistant_text": reply.text,
            "source_status": source.feedback_status,
            "reply_status": reply.feedback_status,
            "evaluated": source.feedback_status == reply.feedback_status == "evaluated",
            "voice_input": source.id in voice,
            "voice_evidence": (
                voice_evidence(source.text, voice[source.id])
                if source.id in owned_voice
                else ({"aligned": False, "uncertain_spans": []} if source.id in voice else {})
            ),
            "corrections": corrections.get(source.id, []),
        }
        for source, reply in pairs
    ]
    fingerprint = hashlib.sha256(
        json.dumps(
            {
                "turns": all_turns,
                # CAS includes current ASR facts without sending provider IDs or metadata.
                "voice_versions": [
                    {
                        "id": job.id,
                        "source_message_id": job.source_message_id,
                        "owner": job.telegram_user_id,
                        "chat": job.telegram_chat_id,
                        "message": job.telegram_message_id,
                        "status": job.status,
                        "revision": job.revision,
                        "transcript": job.transcript,
                        "confirmed_text": job.confirmed_text,
                        "asr_metadata": job.asr_metadata,
                    }
                    for job in voice_jobs
                ],
            }
            if voice_jobs
            else [
                {key: value for key, value in turn.items() if key != "voice_evidence"}
                for turn in all_turns
            ],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    eligible = [
        turn
        for turn in all_turns
        if "clarification"
        not in {
            turn["source_status"],
            turn["reply_status"],
        }
    ]
    selected = eligible[-16:]
    language = user.interface_language if user.interface_language in {"ru", "uk", "en"} else "ru"
    # Preserve the fingerprint of raw historical rows, but never feed a known
    # misleading explanation back into a new generation.
    for turn in selected:
        job = owned_voice.get(turn["source_message_id"])
        if job is not None:
            safe_text = context_text(turn["user_text"], job)
            if safe_text != turn["user_text"]:
                turn["user_text"] = safe_text
                # Historical broad edits may repeat a masked clause verbatim.
                turn["corrections"] = [
                    c for c in turn["corrections"] if c["original"] in safe_text
                ]
        for edit in turn["corrections"]:
            checked = checked_edit(
                turn["user_text"],
                Correction(original=edit["original"], corrected=edit["corrected"],
                           explanation_ru=edit["explanation"], kind=edit["kind"]),
                language,
            )
            edit.update(original=checked.original, corrected=checked.corrected,
                        explanation=checked.explanation_ru)
    while len(selected) >= 3:
        try:
            build_recap_payload(
                selected, language, {turn["source_message_id"] for turn in selected}
            )
            break
        except PayloadLimitError:
            # Drop whole oldest exchanges; never truncate words, conditions or negations.
            selected = selected[1:]
    return RecapSnapshot(
        user_id,
        session_id,
        conversation.id,
        conversation.history_reset_after_id,
        tuple(turn["source_message_id"] for turn in selected),
        fingerprint,
        language,
        tuple(selected),
        len(selected) < len(all_turns),
    )


async def _record(session: AsyncSession, snapshot: RecapSnapshot, *, lock: bool = False):
    statement = select(PracticeRecap).where(
        PracticeRecap.session_id == snapshot.session_id,
        PracticeRecap.telegram_user_id == snapshot.user_id,
    )
    if lock:
        statement = statement.with_for_update()
    return (
        await session.execute(
            statement.execution_options(
                populate_existing=True,
            )
        )
    ).scalar_one_or_none()


def _matches(row: PracticeRecap, snapshot: RecapSnapshot) -> bool:
    return (
        row.source_fingerprint == snapshot.fingerprint
        and row.reset_after_id == snapshot.reset_after_id
        and row.source_message_ids == list(snapshot.source_ids)
        and row.conversation_id == snapshot.conversation_id
    )


_LIST_CLAIM = re.compile(r"\b(?:назва\w*|перечисл\w*|переліч\w*|named|listed)\b", re.I)
_COUNT = re.compile(r"\b(?:\d+|dv[ěa]|tři|čtyři|pět|šest|sedm|osm|devět|deset)\b", re.I)
_REPORTED_HOUR = re.compile(
    r"\b(?:řekl[ai]?|říkal[ai]?|začínáme|začíná)\s+(?:jsem\s+)?(?:v|ve)\s+"
    r"(?:[01]?\d|2[0-3]|jednu|dvě|tři|čtyři|pět|šest|sedm|osm|devět|deset|jedenáct|dvanáct)"
    r"\s+hodin\w*\b", re.I,
)
_UNCONFIRMED_TIME = re.compile(
    r"[;,.]\s*(?:(?:время|час)\s+(?:\w+\s+){0,2}не\s+(?:подтвержд|підтвердж)\w*|"
    r"(?:the )?time (?:was |is )?(?:not confirmed|unconfirmed))[.!]?$", re.I,
)


def _ground_recap(
    content: PracticeRecapContent, turns: list[dict], language: str,
) -> PracticeRecapContent:
    """Discard optional overclaims, never invent a time, agreement or list."""
    by_id = {t["source_message_id"]: t["user_text"] for t in turns}
    # Výpověď alone does not establish an employment relationship. An
    # assistant's interpretation cannot supply that evidence for the learner.
    lease = re.compile(
        r"\b(?:pronajím|(?:pro)?nájm|(?:pro)?nájem|kauc|аренд|оренд|lease|rent)\w*", re.I,
    )
    employment = re.compile(
        r"\b(?:zaměstna|pracovní (?:poměr|smlouv)|prác|šéf|работ|робот|job|employ)\w*", re.I,
    )
    learner = " ".join(by_id.values())
    lease_only = lease.search(learner) and not employment.search(learner)

    def unsupported(text: str, ids) -> bool:
        from czech_tutor.tutor.fact_guard import unsupported_claim

        if unsupported_claim(text, [by_id[i] for i in sorted(ids)]):
            return True
        sources = " ".join(by_id[i] for i in ids)
        if (lease_only or (lease.search(sources) and not employment.search(sources))) and re.search(
            r"\b(?:увольн|звільнен|resign|dismissal|fired|employment)\w*", text, re.I,
        ):
            return True
        return any(suspect_rule(text, by_id[i]) for i in ids)

    topics = []
    for topic in content.topics:
        if unsupported(topic.text, topic.source_ids):
            continue
        text = topic.text
        evidence = [by_id[i] for i in topic.source_ids]
        stated = any(_REPORTED_HOUR.search(line) and "?" not in line for line in evidence)
        if stated and not re.search(r"nepotvrd|nevím|nejist|možná|snad", " ".join(evidence), re.I):
            text = _UNCONFIRMED_TIME.sub(".", text)
        topics.append(topic.model_copy(update={"text": text}))
    if not topics:
        # Keep a grounded topic even if the only generated title was corrupted.
        title = {"en": "Conversation practice", "uk": "Розмовна практика",
                 "ru": "Разговорная практика"}[language]
        topics = [content.topics[0].model_copy(update={"text": title})]
    successes = [
        item for item in content.successes
        if not unsupported(item.text, item.source_ids)
        and not mixed_scripts(item.quote_cs)
        and not (_LIST_CLAIM.search(item.text) and _COUNT.search(item.quote_cs)
                 and not re.search(r"количеств|кількіст|число|how many|number|count",
                                   item.text, re.I)
                 and not re.search(r"[:,]|\b(?:a|nebo)\b", item.quote_cs, re.I))
    ]
    phrases = [item for item in content.phrases
               if not mixed_scripts(item.phrase_cs)
               and not unsupported(item.meaning, item.source_ids)]
    step = content.next_step
    if unsupported(step, by_id):
        step = {"ru": "Добавь одну деталь к разговору.", "uk": "Додай одну деталь до розмови.",
                "en": "Add one detail to the conversation."}[language]
    return content.model_copy(update={
        "topics": topics, "successes": successes, "phrases": phrases, "next_step": step,
    })


def _local_language_recap(turns: list[dict], language: str) -> PracticeRecapContent:
    """A visibly reduced source-based recap, never a translation or learner success."""
    # Recheck source shape and minimum evidence rather than turn a missing result
    # into apparent success. The provider's rejected text is deliberately unused.
    build_recap_payload(turns, language, {turn["source_message_id"] for turn in turns})
    title, sample_label, step = {
        "ru": (
            f"Сокращённый итог. Обменов репликами: {len(turns)}.",
            "Образец из разбора",
            "Вернись к последней теме разговора и добавь одну деталь.",
        ),
        "uk": (
            f"Скорочений підсумок. Обмінів репліками: {len(turns)}.",
            "Зразок із розбору",
            "Повернися до останньої теми розмови й додай одну деталь.",
        ),
        "en": (
            f"Shortened recap. Exchanges: {len(turns)}.",
            "Example from feedback",
            "Return to the last conversation topic and add one detail.",
        ),
    }[language]
    topics = [{"text": title, "source_ids": [turn["source_message_id"] for turn in turns]}]
    # Saved, checked corrections already appear in the ordinary practice summary.
    # Repeat at most one brief example, never label it learned or independently used.
    for turn in reversed(turns):
        if not turn["evaluated"]:
            continue
        for edit in turn.get("corrections", []):
            original, corrected = edit.get("original", ""), edit.get("corrected", "")
            if (
                not original
                or not corrected
                or original not in turn["user_text"]
                or max(len(original), len(corrected)) > 40
                or mixed_scripts(original)
                or mixed_scripts(corrected)
                or re.search(r"[а-яіїєґё]", original + corrected, re.I)
            ):
                continue
            if turn["voice_input"]:
                from czech_tutor.tutor.practice_voice_evidence import clear_voice_fragment

                if not clear_voice_fragment(
                    turn["user_text"], original, turn.get("voice_evidence", {})
                ):
                    continue
            topics.append(
                {
                    "text": f"{sample_label}: «{original}» → «{corrected}».",
                    "source_ids": [turn["source_message_id"]],
                }
            )
            break
        if len(topics) > 1:
            break
    result = PracticeRecapContent.model_validate(
        {
            "topics": topics,
            "successes": [],
            "phrases": [],
            "next_step": step,
        }
    )
    result = _ground_recap(result, turns, language)
    try:
        validate_recap_sources(result, turns, language=language)
    except RecapSourceValidationError as error:
        if len(result.topics) != 2 or error.reason != "unsupported_claim":
            raise
        # A quoted edit can itself look like an unsupported achievement.
        # Remove that optional sample and revalidate the entire remaining recap.
        result = result.model_copy(update={"topics": result.topics[:1]})
        validate_recap_sources(result, turns, language=language)
    return result


async def _generate_recap_with_language_recovery(*args, **kwargs) -> PracticeRecapContent:
    try:
        return await generate_practice_recap(*args, **kwargs)
    except RecapValidationError as error:
        if error.stage != "sources" or error.reason != "wrong_interface_language":
            raise
        result = _local_language_recap(args[2], kwargs["language"])
        logger.warning(
            "Practice recap degraded stage=sources reason=wrong_interface_language "
            "recovery=local_shortened"
        )
        return result


def _apply(
    summary: PracticeSummary,
    row: PracticeRecap | None,
    snapshot: RecapSnapshot,
) -> PracticeSummary:
    if len(snapshot.turns) < 3:
        return summary.model_copy(update={"recap_status": "too_short"})
    if row is None:
        return summary
    if not _matches(row, snapshot):
        return summary.model_copy(update={"recap_status": "unavailable"})
    if row.state == "ready" and row.result is not None:
        try:
            content = PracticeRecapContent.model_validate(row.result)
            content = sanitize_recap_successes(content, list(snapshot.turns))
            content = _ground_recap(content, list(snapshot.turns), row.interface_language)
            validate_recap_sources(content, list(snapshot.turns), language=row.interface_language)
        except (ValueError, KeyError, TypeError):
            return summary.model_copy(update={"recap_status": "unavailable"})
        return summary.model_copy(
            update={
                "recap_status": "ready",
                "recap_language": row.interface_language,
                "recap_topics": content.topics,
                "recap_successes": content.successes,
                "recap_phrases": content.phrases,
                "recap_next_step": (
                    summary.recap_next_step
                    if summary.review_focus or summary.practice_points
                    else content.next_step
                ),
                "recap_partial": snapshot.partial,
                "recap_source_message_ids": list(snapshot.source_ids),
            }
        )
    since = _utc(row.submitted_at or row.created_at)
    pending = row.state in {"pending", "submitted"} and datetime.now(UTC) - since < _PENDING_WINDOW
    return summary.model_copy(update={"recap_status": "generating" if pending else "unavailable"})


async def attach_cached_recap(
    session: AsyncSession,
    user_id: int,
    summary: PracticeSummary,
) -> PracticeSummary:
    """Read and validate a saved recap; never acquire a slot or invoke a provider."""
    if summary.session_id is None:
        return summary
    snapshot = await _snapshot(session, user_id, summary.session_id)
    if snapshot is None:
        return PracticeSummary()
    return _apply(summary, await _record(session, snapshot), snapshot)


async def _release_slot(guard: UsageGuard, token: str) -> None:
    async def release():
        async with asyncio.timeout(2):
            await guard.release_slot(token)

    task = asyncio.create_task(release())
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            break
    try:
        task.result()
    except Exception:
        logger.warning("Failed to release practice recap slot")
    if cancelled:
        raise asyncio.CancelledError


class RecapService:
    def __init__(
        self,
        sessions: Sessions,
        client: httpx.AsyncClient,
        api_key: str,
        guard: UsageGuard,
        has_access: Callable[[int], Awaitable[bool]],
        *,
        timeout_seconds: float = 15,
    ):
        if not 0 < timeout_seconds <= 15:
            raise ValueError("Practice recap deadline must be between zero and fifteen seconds")
        self.sessions, self.client, self.api_key = sessions, client, api_key
        self.guard, self.has_access, self.timeout_seconds = guard, has_access, timeout_seconds

    async def _read(self, user_id: int, session_id: int) -> PracticeSummary:
        async with self.sessions.begin() as session:
            summary = await load_finished_summary(session, user_id, session_id)
            return await attach_cached_recap(session, user_id, summary)

    async def _claim(self, user_id: int, session_id: int):
        async with self.sessions.begin() as session:
            snapshot = await _snapshot(session, user_id, session_id, lock=True)
            if snapshot is None:
                return None, None
            row = await _record(session, snapshot, lock=True)
            if row is not None or len(snapshot.turns) < 3:
                return None, None
            token = str(uuid4())
            session.add(
                PracticeRecap(
                    session_id=session_id,
                    telegram_user_id=user_id,
                    conversation_id=snapshot.conversation_id,
                    state="pending",
                    generation_token=token,
                    reset_after_id=snapshot.reset_after_id,
                    source_message_ids=list(snapshot.source_ids),
                    source_fingerprint=snapshot.fingerprint,
                    interface_language=snapshot.language,
                    created_at=datetime.now(UTC),
                )
            )
            await session.flush()
            return snapshot, token

    async def _submitted(self, snapshot: RecapSnapshot, token: str) -> bool:
        async with self.sessions.begin() as session:
            current = await _snapshot(session, snapshot.user_id, snapshot.session_id, lock=True)
            if current is None:
                return False
            row = await _record(session, current, lock=True)
            if (
                row is None
                or row.state != "pending"
                or row.generation_token != token
                or not _matches(row, current)
            ):
                return False
            row.state, row.submitted_at = "submitted", datetime.now(UTC)
            return True

    async def _complete(
        self,
        snapshot: RecapSnapshot,
        token: str,
        result: PracticeRecapContent,
    ) -> bool:
        async with self.sessions.begin() as session:
            current = await _snapshot(session, snapshot.user_id, snapshot.session_id, lock=True)
            if current is None:
                return False
            row = await _record(session, current, lock=True)
            if (
                row is None
                or row.state != "submitted"
                or row.generation_token != token
                or not _matches(row, current)
            ):
                return False
            validate_recap_sources(result, list(current.turns), language=current.language)
            result = _ground_recap(result, list(current.turns), current.language)
            row.state, row.result = "ready", result.model_dump(mode="json")
            return True

    async def _failed(self, user_id: int, session_id: int, token: str) -> None:
        try:
            async with asyncio.timeout(2):
                async with self.sessions.begin() as session:
                    current = await _snapshot(session, user_id, session_id, lock=True)
                    if current is None:
                        return
                    row = await _record(session, current, lock=True)
                    if row is not None and row.generation_token == token and row.state != "ready":
                        row.state = "unavailable"
        except Exception:
            logger.warning("Failed to record practice recap failure")

    async def generate(self, user_id: int, session_id: int) -> PracticeSummary:
        slot = generation_token = None
        stage = "access"
        try:
            async with asyncio.timeout(self.timeout_seconds):
                if not await self.has_access(user_id):
                    return PracticeSummary()
                stage = "cache_read"
                existing = await self._read(user_id, session_id)
                if existing.session_id is None or existing.recap_status != "not_requested":
                    return existing
                if self.guard is None or not self.api_key:
                    return existing.model_copy(update={"recap_status": "unavailable"})
                stage = "slot"
                slot = await self.guard.acquire_recap_slot(user_id, f"session:{session_id}")
                if slot is None:
                    return existing.model_copy(update={"recap_status": "unavailable"})
                stage = "claim"
                snapshot, generation_token = await self._claim(user_id, session_id)
                stage = "submit"
                if snapshot is None or not await self._submitted(snapshot, generation_token):
                    return await self._read(user_id, session_id)
                # The submitted boundary commits before budget admission/provider I/O. Any
                # ambiguous outcome remains non-retryable, including process cancellation.
                stage = "provider"
                result = await generate_metered_reply(
                    _generate_recap_with_language_recovery,
                    self.guard,
                    user_id,
                    f"recap:session:{session_id}",
                    self.client,
                    self.api_key,
                    list(snapshot.turns),
                    language=snapshot.language,
                    allowed_source_ids=set(snapshot.source_ids),
                    usage_purpose="recap",
                    usage_failure_timeout_seconds=2,
                )
                stage = "access"
                if not await self.has_access(user_id):
                    await self._failed(user_id, session_id, generation_token)
                    return PracticeSummary()
                stage = "complete"
                await self._complete(snapshot, generation_token, result)
                stage = "cache_read"
                return await self._read(user_id, session_id)
        except asyncio.CancelledError:
            if generation_token is not None:
                await self._failed(user_id, session_id, generation_token)
            raise
        except Exception as error:
            reason = "deadline_exceeded" if isinstance(error, TimeoutError) else "unexpected_error"
            error_class = type(error).__name__
            schema_issues = "-"
            if isinstance(error, RecapValidationError):
                stage, reason, error_class = error.stage, error.reason, error.error_class
                schema_issues = ",".join(error.schema_issues) or "-"
            logger.warning(
                "Practice recap generation failed stage=%s error_class=%s reason=%s "
                "schema_issues=%s",
                stage,
                error_class,
                reason,
                schema_issues,
            )
            if generation_token is not None:
                await self._failed(user_id, session_id, generation_token)
            try:
                if not await self.has_access(user_id):
                    return PracticeSummary()
                result = await self._read(user_id, session_id)
            except Exception:
                return PracticeSummary(recap_status="unavailable")
            return result.model_copy(update={"recap_status": "unavailable"})
        finally:
            if slot is not None:
                await _release_slot(self.guard, slot)

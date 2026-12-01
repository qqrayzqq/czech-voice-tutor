"""Short transactional snapshots and compare-and-swap writes for compaction."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from czech_tutor.persistence.history import get_recent_turns
from czech_tutor.persistence.models import CompactionJob, Conversation, Message
from czech_tutor.tutor.memory_schemas import ConversationMemory

COOLDOWN = timedelta(minutes=15)
CLAIM_LEASE = timedelta(minutes=2)
MAX_COMPACTION_DELTA_BYTES = 24_000


@dataclass(frozen=True)
class MemoryTurn:
    source_id: int
    user: str
    assistant: str


@dataclass(frozen=True)
class MemoryWork:
    key: str
    conversation_id: int
    user_id: int
    reset_after_id: int
    base_version: int
    through_id: int
    previous: dict | None
    turns: tuple[MemoryTurn, ...]

    @property
    def allowed_source_ids(self) -> set[int]:
        previous = (
            ConversationMemory.model_validate(self.previous).source_ids if self.previous else set()
        )
        return previous | {turn.source_id for turn in self.turns}


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def _sources_valid(
    session: AsyncSession, conversation: Conversation, source_ids: set[int], through_id: int
) -> bool:
    if not source_ids:
        return True
    source = aliased(Message)
    reply = aliased(Message)
    result = await session.execute(
        select(source.id)
        .join(reply, reply.reply_to_message_id == source.id)
        .where(
            source.id.in_(source_ids),
            source.id > conversation.history_reset_after_id,
            source.id <= through_id,
            source.conversation_id == conversation.id,
            source.role == "user",
            source.generation_status == "completed",
            source.feedback_status.not_in(("clarification", "superseded")),
            reply.conversation_id == conversation.id,
            reply.role == "assistant",
            reply.feedback_status.not_in(("clarification", "superseded")),
            reply.telegram_chat_id.is_not(None),
            reply.telegram_message_id.is_not(None),
        )
    )
    return set(result.scalars()) == source_ids


async def validate_stored_memory(
    session: AsyncSession, conversation: Conversation
) -> ConversationMemory | None:
    """Clear unsafe memory in the caller's transaction; the caller must commit it."""
    if conversation.memory is None:
        return None
    try:
        memory = ConversationMemory.model_validate(conversation.memory)
    except ValidationError:
        memory = None
    valid = (
        memory is not None
        and conversation.memory_through_id > conversation.history_reset_after_id
        and await _sources_valid(
            session, conversation, memory.source_ids, conversation.memory_through_id
        )
    )
    if valid:
        return memory
    # A conditional update cannot clear a newer concurrently saved version.
    result = await session.execute(
        update(Conversation)
        .where(
            Conversation.id == conversation.id,
            Conversation.memory_version == conversation.memory_version,
        )
        .values(memory=None, memory_through_id=0, memory_version=Conversation.memory_version + 1)
    )
    if result.rowcount:
        await session.flush()
    return None


async def _locked_conversation(
    session: AsyncSession, conversation_id: int, user_id: int
) -> Conversation | None:
    return (
        await session.execute(
            select(Conversation)
            .where(Conversation.id == conversation_id, Conversation.telegram_user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def reserve_compaction(
    session: AsyncSession, user_id: int, now: datetime
) -> MemoryWork | None:
    now = _aware(now)
    conversation = (
        await session.execute(
            select(Conversation)
            .where(Conversation.telegram_user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if conversation is None:
        return None
    previous = await validate_stored_memory(session, conversation)
    jobs = list(
        (
            await session.execute(
                select(CompactionJob).where(
                    CompactionJob.conversation_id == conversation.id,
                    CompactionJob.reset_after_id == conversation.history_reset_after_id,
                )
            )
        ).scalars()
    )
    if any(
        job.state == "submitted"
        or (job.state in ("claimed", "failed") and _aware(job.lease_until) > now)
        for job in jobs
        if job.base_version == conversation.memory_version
    ):
        return None
    pairs = await get_recent_turns(
        session,
        conversation.id,
        2**63 - 1,
        limit=32,
        after_source_id=conversation.memory_through_id,
        oldest_first=True,
    )
    size = sum(len(user.text) + len(reply.text) for user, reply in pairs)
    if len(pairs) < 14 and size < 6000:
        return None
    if len(pairs) < 2:
        return None
    prefix: list[tuple[Message, Message]] = []
    delta: list[dict] = []
    for user, reply in pairs[: max(1, len(pairs) - 6)]:
        candidate = [
            *delta,
            {"source_message_id": user.id, "user_text": user.text, "assistant_text": reply.text},
        ]
        # The delta is JSON inside the outer request's message string. Account
        # for both encodings, including quotes/backslashes, and leave headroom
        # below 49152 bytes for previous memory, instructions and the schema.
        serialized = json.dumps(candidate, ensure_ascii=False)
        wire_size = len(json.dumps(serialized, ensure_ascii=False).encode("utf-8"))
        if wire_size > MAX_COMPACTION_DELTA_BYTES:
            break
        delta = candidate
        prefix.append((user, reply))
    if not prefix:
        return None
    through_id = prefix[-1][0].id
    key = uuid4().hex
    existing = next((job for job in jobs if job.through_id == through_id), None)
    if existing is None:
        inserted = (
            await session.execute(
                insert(CompactionJob)
                .values(
                    key=key,
                    conversation_id=conversation.id,
                    user_id=user_id,
                    reset_after_id=conversation.history_reset_after_id,
                    base_version=conversation.memory_version,
                    through_id=through_id,
                    state="claimed",
                    lease_until=now + CLAIM_LEASE,
                    created_at=now,
                )
                .on_conflict_do_nothing(
                    index_elements=["conversation_id", "reset_after_id", "through_id"]
                )
                .returning(CompactionJob.key)
            )
        ).scalar_one_or_none()
        if inserted is None:
            return None
    else:
        # Rotate the key so an expired pre-submit worker cannot act on a new claim.
        existing.key = key
        existing.state = "claimed"
        existing.base_version = conversation.memory_version
        existing.lease_until = now + CLAIM_LEASE
        existing.created_at = now
    await session.flush()
    return MemoryWork(
        key,
        conversation.id,
        user_id,
        conversation.history_reset_after_id,
        conversation.memory_version,
        through_id,
        previous.model_dump() if previous else None,
        tuple(MemoryTurn(user.id, user.text, reply.text) for user, reply in prefix),
    )


async def _current_work(
    session: AsyncSession, work: MemoryWork, state: str
) -> tuple[Conversation, CompactionJob] | None:
    conversation = await _locked_conversation(session, work.conversation_id, work.user_id)
    job = (
        await session.execute(
            select(CompactionJob)
            .where(CompactionJob.key == work.key)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if conversation is None or job is None or job.state != state:
        return None
    valid = (
        job.state == state
        and job.user_id == work.user_id
        and job.conversation_id == work.conversation_id
        and job.base_version == work.base_version
        and job.through_id == work.through_id
        and job.reset_after_id == work.reset_after_id
        and conversation.memory_version == work.base_version
        and conversation.history_reset_after_id == work.reset_after_id
        and conversation.memory_through_id < work.through_id
    )
    if valid:
        await validate_stored_memory(session, conversation)
        valid = conversation.memory_version == work.base_version and await _sources_valid(
            session, conversation, work.allowed_source_ids, work.through_id
        )
    if not valid:
        if job.state in ("claimed", "submitted"):
            job.state = "stale"
        return None
    return conversation, job


async def mark_compaction_submitted(session: AsyncSession, work: MemoryWork) -> bool:
    current = await _current_work(session, work, "claimed")
    if current is None:
        return False
    current[1].state = "submitted"
    # The caller commits this marker before the external POST.
    await session.flush()
    return True


async def complete_compaction(session: AsyncSession, work: MemoryWork, memory: dict) -> bool:
    try:
        validated = ConversationMemory.model_validate(memory)
    except ValidationError:
        return False
    if not validated.source_ids <= work.allowed_source_ids:
        return False
    current = await _current_work(session, work, "submitted")
    if current is None:
        return False
    conversation, job = current
    result = await session.execute(
        update(Conversation)
        .where(
            Conversation.id == work.conversation_id,
            Conversation.telegram_user_id == work.user_id,
            Conversation.history_reset_after_id == work.reset_after_id,
            Conversation.memory_version == work.base_version,
        )
        .values(
            memory=validated.model_dump(),
            memory_through_id=work.through_id,
            memory_version=Conversation.memory_version + 1,
        )
    )
    job.state = "completed" if result.rowcount else "stale"
    await session.flush()
    return bool(result.rowcount)


async def fail_compaction(session: AsyncSession, key: str) -> None:
    await session.execute(
        update(CompactionJob)
        .where(CompactionJob.key == key, CompactionJob.state.in_(("claimed", "submitted")))
        .values(state="failed", lease_until=datetime.now(UTC) + COOLDOWN)
    )


async def invalidate_conversation_memory(session: AsyncSession, conversation_id: int) -> None:
    """Use in the same transaction that withdraws a source, also cancelling pending work."""
    await session.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(memory=None, memory_through_id=0, memory_version=Conversation.memory_version + 1)
    )

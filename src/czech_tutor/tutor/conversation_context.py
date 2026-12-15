"""One context boundary for both text and voice replies."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.history import get_recent_turns
from czech_tutor.persistence.memory import validate_stored_memory
from czech_tutor.persistence.memory_evidence import find_memory_evidence
from czech_tutor.persistence.models import Conversation
from czech_tutor.tutor.exercise import historical_input
from czech_tutor.tutor.practice import is_next_step_starter
from czech_tutor.tutor.vocabulary_recall import select_recall
from czech_tutor.tutor.voice_context import masked_inputs


@dataclass(frozen=True)
class ContextSnapshot:
    history: list[tuple[str, str]]
    memory: str | None
    latest_reply_id: int = 0


async def history_for_turns(
    session: AsyncSession, user_id: int | None, turns, *, evidence=(), recall=None,
) -> tuple[list[tuple[str, str]], dict[int, str]]:
    inputs = {getattr(user, "id", None): user.text for user, _ in turns}
    inputs.update({quote.source_id: quote.text for quote in evidence})
    if recall and "learner_request" in recall:
        inputs[recall["source_id"]] = recall["learner_request"]
    masked = await masked_inputs(session, user_id, inputs) if user_id is not None else {}
    history = [
        (
            historical_input(masked.get(getattr(user, "id", None), user.text),
                             getattr(user, "telegram_message_id", None)),
            reply.text,
        )
        for user, reply in turns
    ]
    return history, masked


async def load_conversation_context(
    session: AsyncSession,
    conversation: Conversation,
    before_source_id: int,
    *,
    query_text: str | None = None,
    now: datetime | None = None,
) -> ContextSnapshot:
    memory = await validate_stored_memory(session, conversation)
    cursor = conversation.memory_through_id if memory else 0
    if cursor >= before_source_id:
        memory, cursor = None, 0
    recent = await get_recent_turns(session, conversation.id, before_source_id, limit=16)
    pairs = [(user, reply) for user, reply in recent if user.id > cursor]
    selected = []
    used = 0
    for user, reply in reversed(pairs):
        size = len(user.text) + len(reply.text)
        if used + size > 6000:
            break
        selected.append((user, reply))
        used += size
    selected.reverse()
    # Pin a recent exercise together with its initial scene and all attempts.
    # The negative Telegram message ID distinguishes server intent from pasted text.
    starts = [
        i
        for i, (user, _) in enumerate(recent)
        if user.telegram_message_id is not None
        and user.telegram_message_id < 0
        and is_next_step_starter(user.text)
    ]
    if starts and len(recent) - starts[-1] <= 4:
        exercise = recent[starts[-1] :]
        if sum(len(u.text) + len(a.text) for u, a in exercise) <= 14000:
            selected = exercise
    memory_json = memory.model_dump_json() if memory else None
    has_older_context = cursor > 0 or len(pairs) == 16 or len(selected) < len(pairs)
    evidence = []
    recall = None
    if query_text is not None:
        recall = await select_recall(
            session,
            conversation.id,
            before_source_id,
            recent,
            selected,
            now=now or datetime.now(UTC),
            query=query_text,
        )
    if query_text is not None and has_older_context:
        evidence = await find_memory_evidence(
            session,
            conversation,
            selected[0][0].id if selected else before_source_id,
            query_text,
        )
    history, masked = await history_for_turns(
        session, getattr(conversation, "telegram_user_id", None), selected,
        evidence=evidence, recall=recall,
    )
    if evidence or recall:
        envelope = {
            "summary": memory.model_dump() if memory else None,
            "source_quotes": [
                dict(q.as_dict(), text=masked.get(q.source_id, q.text)) for q in evidence
            ],
        }
        if recall:
            if recall.get("source_id") in masked:
                recall = dict(recall, learner_request=masked[recall["source_id"]])
            envelope["recall"] = recall
        memory_json = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))
    return ContextSnapshot(history, memory_json, selected[-1][1].id if selected else 0)

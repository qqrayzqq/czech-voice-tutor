"""One context boundary for both text and voice replies."""

import json
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.history import get_recent_turns
from czech_tutor.persistence.memory import validate_stored_memory
from czech_tutor.persistence.memory_evidence import find_memory_evidence
from czech_tutor.persistence.models import Conversation


@dataclass(frozen=True)
class ContextSnapshot:
    history: list[tuple[str, str]]
    memory: str | None
    latest_reply_id: int = 0


async def load_conversation_context(
    session: AsyncSession, conversation: Conversation, before_source_id: int,
    *, query_text: str | None = None,
) -> ContextSnapshot:
    memory = await validate_stored_memory(session, conversation)
    cursor = conversation.memory_through_id if memory else 0
    if cursor >= before_source_id:
        memory, cursor = None, 0
    pairs = await get_recent_turns(
        session, conversation.id, before_source_id, limit=16, after_source_id=cursor
    )
    selected = []
    used = 0
    for user, reply in reversed(pairs):
        size = len(user.text) + len(reply.text)
        if used + size > 6000:
            break
        selected.append((user, reply))
        used += size
    selected.reverse()
    memory_json = memory.model_dump_json() if memory else None
    has_older_context = cursor > 0 or len(pairs) == 16 or len(selected) < len(pairs)
    if query_text is not None and has_older_context:
        evidence = await find_memory_evidence(
            session, conversation, selected[0][0].id if selected else before_source_id, query_text,
        )
        if evidence:
            memory_json = json.dumps({
                "summary": memory.model_dump() if memory else None,
                "source_quotes": [quote.as_dict() for quote in evidence],
            }, ensure_ascii=False, separators=(",", ":"))
    return ContextSnapshot(
        [(user.text, reply.text) for user, reply in selected],
        memory_json,
        selected[-1][1].id if selected else 0,
    )

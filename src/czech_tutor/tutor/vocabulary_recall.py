"""Find one previously requested expression for a returning learner."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.history import get_recent_turns
from czech_tutor.persistence.models import Message

_PRAGUE = ZoneInfo("Europe/Prague")
_WORD_REQUESTS = (
    "jak se řekne", "jak se to řekne", "jak říct", "jak říci", "jak to říct",
    "nevím, jak říct", "nemůžu si vzpomenout na slovo",
    "как сказать", "как будет по-чешски", "как по-чешски", "забыл слово", "забыла слово",
    "як сказати", "як буде чеською", "як чеською", "забув слово", "забула слово",
)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def select_recall(
    session: AsyncSession, conversation_id: int, before_id: int,
    recent: list[tuple[Message, Message]], selected: list[tuple[Message, Message]],
    *, now: datetime,
) -> dict | None:
    if not recent:
        return None
    latest = _utc(recent[-1][1].created_at)
    today = now.astimezone(_PRAGUE).date()
    previous = latest.astimezone(_PRAGUE).date()
    if previous >= today or now - latest < timedelta(hours=4):
        return None

    # A request becomes due on its second local morning. Once a conversation
    # resumes, subsequent evenings only consider newly due expressions.
    first_date = max(today - timedelta(days=7), previous - timedelta(days=1))
    start = datetime.combine(first_date, time.min, _PRAGUE).astimezone(UTC)
    end = datetime.combine(today - timedelta(days=1), time.min, _PRAGUE).astimezone(UTC)
    candidates = recent
    if len(recent) == 16 and _utc(recent[0][1].created_at) >= start:
        candidates = await get_recent_turns(
            session, conversation_id, before_id, limit=32, reply_window=(start, end),
        )
    for source, reply in reversed(candidates):
        if not start <= _utc(reply.created_at) < end:
            continue
        if len(source.text) > 500 or len(reply.text) > 600:
            continue
        if not any(marker in source.text.casefold() for marker in _WORD_REQUESTS):
            continue
        for position, (fresh, _) in enumerate(selected, start=1):
            if fresh.id == source.id:
                return {"history_turn": position}
        return {"source_id": source.id, "learner_request": source.text, "tutor_reply": reply.text}
    return None

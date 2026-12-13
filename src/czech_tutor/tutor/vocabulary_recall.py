"""Select an optional expression to practise in the conversation."""

import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.history import get_recent_turns
from czech_tutor.persistence.models import Message, MessageCorrection
from czech_tutor.tutor.schemas import (
    DIACRITICS_EXPLANATION_EN,
    DIACRITICS_EXPLANATION_RU,
    DIACRITICS_EXPLANATION_UK,
)
from czech_tutor.tutor.spoken_numbers import count_words_as_digits

_SHORT_PHRASE = re.compile(r"[a-záčďéěíňóřšťúůýž0-9]+(?: [a-záčďéěíňóřšťúůýž0-9]+){0,3}", re.I)
_PRAGUE = ZoneInfo("Europe/Prague")
_WORD_REQUESTS = (
    "jak se řekne", "jak se to řekne", "jak říct", "jak říci", "jak to říct",
    "nevím, jak říct", "nemůžu si vzpomenout na slovo",
    "как сказать", "как будет по-чешски", "как по-чешски", "забыл слово", "забыла слово",
    "як сказати", "як буде чеською", "як чеською", "забув слово", "забула слово",
)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def _recent_practice(
    session: AsyncSession, selected: list[tuple[Message, Message]], query: str, now: datetime,
) -> dict | None:
    # Offer this turn only once, after two intervening delivered exchanges.
    if len(selected) < 3:
        return None
    source, reply = selected[-3]
    if not timedelta(0) <= now - _utc(reply.created_at) < timedelta(hours=4):
        return None
    if len(source.text) > 500 or len(reply.text) > 600:
        return None
    position = len(selected) - 2
    if any(marker in source.text.casefold() for marker in _WORD_REQUESTS):
        return {"history_turn": position}
    if reply.feedback_status != "evaluated":
        return None
    stmt = (
        select(MessageCorrection.corrected)
        .where(
            MessageCorrection.message_id == source.id,
            MessageCorrection.kind == "error",
            MessageCorrection.explanation_ru.not_in(
                (DIACRITICS_EXPLANATION_RU, DIACRITICS_EXPLANATION_UK, DIACRITICS_EXPLANATION_EN)
            ),
        )
        .order_by(MessageCorrection.id)
        .limit(6)
    )
    subsequent = [user.text for user, _ in selected[-2:]] + [query]
    learner_phrases = [count_words_as_digits(text) for text in subsequent]
    for phrase in (await session.execute(stmt)).scalars():
        if len(phrase) > 64 or not _SHORT_PHRASE.fullmatch(phrase):
            continue
        if not any(char.isalpha() for char in phrase):
            continue
        pattern = r"\b" + re.escape(count_words_as_digits(phrase)) + r"\b"
        if not any(re.search(pattern, text) for text in learner_phrases):
            return {"history_turn": position, "corrected_phrase": phrase}
    return None


async def select_recall(
    session: AsyncSession, conversation_id: int, before_id: int,
    recent: list[tuple[Message, Message]], selected: list[tuple[Message, Message]],
    *, now: datetime, query: str,
) -> dict | None:
    skip = ("připomeň", "pamatuješ", "напомни", "нагадай", "без упражнений", "без вправ",
            "bez cvičení", "změňme téma", "давай сменим тему", "змінимо тему")
    if not recent or any(marker in query.casefold() for marker in skip):
        return None
    latest = _utc(recent[-1][1].created_at)
    today = now.astimezone(_PRAGUE).date()
    previous = latest.astimezone(_PRAGUE).date()
    if previous >= today or now - latest < timedelta(hours=4):
        return await _recent_practice(session, selected, query, now)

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

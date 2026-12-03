"""Atomic reservations shared by all translation workers."""

from datetime import datetime, timedelta

from sqlalchemy import and_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.integrations.deepl import TranslationLimit, TranslationUnavailable
from czech_tutor.persistence.models import FeedbackTranslation, ReplyTranslation, TranslationBudget

# Pilot allocations. Short selections also consume one share of a learner's request budget.
GLOBAL_MONTHLY_CHARACTERS = 100_000
USER_DAILY_UNITS = 5_000


def _cache_target(
    key: dict,
) -> tuple[type[ReplyTranslation] | type[FeedbackTranslation], dict]:
    """Keep existing reply cache keys compatible while separating review fields."""
    key = dict(key)
    if key.get("source_key", "reply") == "reply":
        key.pop("source_key", None)
        return ReplyTranslation, key
    return FeedbackTranslation, key


async def reserve_units(session: AsyncSession, bucket: str, units: int, limit: int) -> None:
    if units > limit:
        raise TranslationLimit
    statement = insert(TranslationBudget).values(bucket=bucket, used=units)
    reserved = await session.execute(statement.on_conflict_do_update(
        index_elements=[TranslationBudget.bucket],
        set_={"used": TranslationBudget.used + units},
        where=TranslationBudget.used <= limit - units,
    ).returning(TranslationBudget.used))
    if reserved.scalar_one_or_none() is None:
        raise TranslationLimit


async def claim_translation(
    session: AsyncSession, key: dict, user_id: int, token: str, now: datetime,
) -> str | None:
    cache, key = _cache_target(key)
    until = now + timedelta(minutes=1)
    statement = insert(cache).values(**key, token=token, lease_until=until)
    claimed = await session.execute(statement.on_conflict_do_update(
        index_elements=list(cache.__table__.primary_key),
        set_={"token": token, "lease_until": until},
        where=and_(cache.translation.is_(None), cache.lease_until <= now),
    ).returning(cache.token))
    if claimed.scalar_one_or_none() is None:
        existing = await session.execute(select(cache.translation).filter_by(**key))
        cached = existing.scalar_one_or_none()
        if cached is None:
            raise TranslationUnavailable
        return cached
    units = key["end_offset"] - key["start_offset"]
    await reserve_units(session, f"month:{now:%Y-%m}", units, GLOBAL_MONTHLY_CHARACTERS)
    await reserve_units(session, f"day:{user_id}:{now:%Y-%m-%d}", max(40, units), USER_DAILY_UNITS)
    return None


async def save_translation(session: AsyncSession, key: dict, token: str, text: str) -> bool:
    cache, key = _cache_target(key)
    saved = await session.execute(
        update(cache).filter_by(**key, token=token).values(translation=text)
        .returning(cache.token)
    )
    return saved.scalar_one_or_none() is not None

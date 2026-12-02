"""Atomic reservations shared by all translation workers."""

from datetime import datetime, timedelta

from sqlalchemy import and_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.integrations.deepl import TranslationLimit, TranslationUnavailable
from czech_tutor.persistence.models import ReplyTranslation, TranslationBudget

# Pilot allocations. Short selections also consume one share of a learner's request budget.
GLOBAL_MONTHLY_CHARACTERS = 100_000
USER_DAILY_UNITS = 5_000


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
    until = now + timedelta(minutes=1)
    statement = insert(ReplyTranslation).values(**key, token=token, lease_until=until)
    claimed = await session.execute(statement.on_conflict_do_update(
        index_elements=list(ReplyTranslation.__table__.primary_key),
        set_={"token": token, "lease_until": until},
        where=and_(ReplyTranslation.translation.is_(None), ReplyTranslation.lease_until <= now),
    ).returning(ReplyTranslation.token))
    if claimed.scalar_one_or_none() is None:
        existing = await session.execute(select(ReplyTranslation.translation).filter_by(**key))
        cached = existing.scalar_one_or_none()
        if cached is None:
            raise TranslationUnavailable
        return cached
    units = key["end_offset"] - key["start_offset"]
    await reserve_units(session, f"month:{now:%Y-%m}", units, GLOBAL_MONTHLY_CHARACTERS)
    await reserve_units(session, f"day:{user_id}:{now:%Y-%m-%d}", max(40, units), USER_DAILY_UNITS)
    return None


async def save_translation(session: AsyncSession, key: dict, token: str, text: str) -> bool:
    saved = await session.execute(
        update(ReplyTranslation).filter_by(**key, token=token).values(translation=text)
        .returning(ReplyTranslation.token)
    )
    return saved.scalar_one_or_none() is not None

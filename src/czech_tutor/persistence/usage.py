"""Small database operations for the pilot usage ledger."""

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.models import User
from czech_tutor.persistence.models.usage import UsageAccount, UsageMutex, UsageOperation


async def lock_usage(session: AsyncSession) -> None:
    # UPSERT first: SELECT FOR UPDATE cannot lock an absent first-run row.
    # UPDATE also serializes SQLite writers used by local tests.
    await session.execute(insert(UsageMutex).values(id=1).on_conflict_do_nothing())
    await session.execute(
        update(UsageMutex).where(UsageMutex.id == 1).values(version=UsageMutex.version + 1)
    )


async def ensure_account(session: AsyncSession, user_id: int) -> UsageAccount:
    await session.execute(insert(User).values(telegram_user_id=user_id).on_conflict_do_nothing())
    await session.execute(insert(UsageAccount).values(user_id=user_id).on_conflict_do_nothing())
    return (
        await session.execute(select(UsageAccount).where(UsageAccount.user_id == user_id))
    ).scalar_one()


async def get_operation(session: AsyncSession, key: str) -> UsageOperation | None:
    return (
        await session.execute(select(UsageOperation).where(UsageOperation.key == key))
    ).scalar_one_or_none()

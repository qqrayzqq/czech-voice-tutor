"""Erasure boundary shared by hosted learning and bot privacy actions."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def erase_personal_audio(session: AsyncSession, user_id: int) -> None:
    # Only the hosted PostgreSQL service shares its database with the card library.
    # Standalone SQLite cards have their own permission and deletion paths.
    bind = getattr(session, "bind", None)
    if bind is None or bind.dialect.name != "postgresql":
        return
    if await session.scalar(text("SELECT current_schema()")) != "public":
        return
    # Serialize with PostgresStore. Keep quota receipts and reject late writes
    # from synthesis admitted before the erasure, even if the card still exists.
    await session.execute(text("SELECT pg_advisory_xact_lock(1835360626, 1)"))
    await session.execute(
        text("DELETE FROM cvt_learning.personal_audio WHERE user_id = :owner"),
        {"owner": user_id},
    )
    await session.execute(
        text(
            "UPDATE cvt_learning.receipt SET digest = replace(digest, :pending, :erased) "
            "WHERE user_id = :owner AND digest LIKE :pattern"
        ),
        {"owner": user_id, "pending": ":pending", "erased": ":erased",
         "pattern": "speech:%:pending"},
    )

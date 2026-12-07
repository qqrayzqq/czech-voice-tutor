from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class Conversation(Base):
    """One continuing conversation per Telegram user."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            "history_reset_after_id >= 0", name="ck_conversations_history_reset_after_id"
        ),
        CheckConstraint("memory_through_id >= 0", name="ck_conversations_memory_through_id"),
        CheckConstraint("memory_version >= 0", name="ck_conversations_memory_version"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
        unique=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    history_reset_after_id: Mapped[int] = mapped_column(BigInteger, server_default="0")

    # Offer attempt watermark: reset boundary or last finished practice source.
    recap_offer_reset_after_id: Mapped[int | None] = mapped_column(BigInteger)

    memory: Mapped[dict | None] = mapped_column(JSON)
    memory_through_id: Mapped[int] = mapped_column(BigInteger, server_default="0")
    memory_version: Mapped[int] = mapped_column(Integer, server_default="0")

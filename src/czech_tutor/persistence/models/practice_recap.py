"""One durable, non-retryable provider boundary per finished practice session."""

from datetime import datetime

from sqlalchemy import JSON, BigInteger, CheckConstraint, DateTime, ForeignKey, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class PracticeRecap(Base):
    __tablename__ = "practice_recaps"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'submitted', 'ready', 'unavailable')",
            name="ck_practice_recap_state",
        ),
        CheckConstraint(
            "interface_language IN ('ru', 'uk', 'en')", name="ck_practice_recap_language"
        ),
    )

    session_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("practice_sessions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    telegram_user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
        index=True,
    )
    conversation_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("conversations.id", ondelete="CASCADE"),
    )
    state: Mapped[str] = mapped_column(Text, server_default="pending")
    generation_token: Mapped[str] = mapped_column(Text)
    reset_after_id: Mapped[int] = mapped_column(BigInteger)
    source_message_ids: Mapped[list[int]] = mapped_column(JSON)
    source_fingerprint: Mapped[str] = mapped_column(Text)
    interface_language: Mapped[str] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

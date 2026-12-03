"""Small, source-backed practice recaps and explicit learner preferences."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class PracticePreference(Base):
    __tablename__ = "practice_preferences"
    __table_args__ = (
        CheckConstraint(
            "goal IN ('general', 'work', 'daily', 'health', 'confidence')",
            name="ck_practice_preferences_goal",
        ),
    )

    telegram_user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    goal: Mapped[str] = mapped_column(Text, server_default="general")


class PracticeSession(Base):
    __tablename__ = "practice_sessions"
    __table_args__ = (
        UniqueConstraint("conversation_id", "last_source_id", name="uq_practice_session_boundary"),
        CheckConstraint(
            "rating IS NULL OR rating IN ('yes', 'partly', 'no')", name="ck_practice_session_rating"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
        index=True,
    )
    conversation_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True,
    )
    first_source_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("messages.id", ondelete="CASCADE"),
    )
    last_source_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("messages.id", ondelete="CASCADE"),
    )
    reset_after_id: Mapped[int] = mapped_column(BigInteger)
    source_message_ids: Mapped[list[int]] = mapped_column(JSON)
    summary: Mapped[dict] = mapped_column(JSON)
    finished_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    rating: Mapped[str | None] = mapped_column(Text)
    rating_comment: Mapped[str | None] = mapped_column(Text)


class PracticeFinishRequest(Base):
    __tablename__ = "practice_finish_requests"

    telegram_user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    request_id: Mapped[str] = mapped_column(Text, primary_key=True)
    session_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("practice_sessions.id", ondelete="CASCADE"),
        index=True,
    )
    notice_attempted: Mapped[bool] = mapped_column(Boolean, server_default=false())

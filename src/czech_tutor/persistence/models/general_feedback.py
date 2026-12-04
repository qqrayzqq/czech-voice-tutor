"""Explicit learner feedback and the one lifetime automatic invitation claim."""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class GeneralFeedback(Base):
    __tablename__ = "general_feedback"
    __table_args__ = (
        UniqueConstraint("user_id", "request_id", name="uq_general_feedback_request"),
        CheckConstraint(
            "value IN ('1', '2', '3', '4', '5', 'yes', 'partly', 'no')",
            name="ck_general_feedback_value",
        ),
        CheckConstraint("length(comment) <= 1000", name="ck_general_feedback_comment"),
        Index("ix_general_feedback_user_created", "user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
    )
    request_id: Mapped[str] = mapped_column(Text)
    value: Mapped[str] = mapped_column(Text)
    comment: Mapped[str] = mapped_column(Text, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    notification_attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GeneralFeedbackPrompt(Base):
    __tablename__ = "general_feedback_prompts"
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

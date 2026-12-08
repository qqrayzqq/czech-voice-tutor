"""Owner-bound reports and content-free pilot events."""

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


class LearnerReport(Base):
    __tablename__ = "learner_reports"
    __table_args__ = (
        UniqueConstraint("user_id", "request_id", name="uq_learner_reports_request"),
        CheckConstraint(
            "kind IN ('correction', 'hint', 'translation', 'voice', 'interface', 'answer')",
            name="ck_learner_reports_kind",
        ),
        CheckConstraint(
            "origin_view IN ('corrections', 'reply')", name="ck_learner_reports_origin"
        ),
        CheckConstraint("length(comment) <= 1000", name="ck_learner_reports_comment"),
        Index("ix_learner_reports_user_created", "user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_user_id", ondelete="CASCADE")
    )
    reply_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("messages.id", ondelete="CASCADE")
    )
    request_id: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    origin_view: Mapped[str | None] = mapped_column(Text)
    comment: Mapped[str] = mapped_column(Text, server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProductEvent(Base):
    __tablename__ = "product_events"
    __table_args__ = (
        UniqueConstraint("user_id", "name", "key", name="uq_product_events_identity"),
        CheckConstraint(
            "name IN ('reply_delivered', 'practice_started', 'practice_finished', "
            "'feedback_opened', 'translation_requested', 'quota_reached', 'report_submitted', "
            "'reminder_sent', 'reminder_opened', 'text_received', 'voice_received', "
            "'feedback_tab_opened', 'answer_tab_opened', 'hint_opened', "
            "'summary_opened', 'summary_details_opened')",
            name="ck_product_events_name",
        ),
        CheckConstraint("length(key) BETWEEN 1 AND 128", name="ck_product_events_key"),
        Index("ix_product_events_created_name", "created_at", "name"),
    )
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_user_id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(Text)
    key: Mapped[str] = mapped_column(Text)
    reply_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("messages.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

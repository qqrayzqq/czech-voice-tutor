"""Owner workflow and content-free beta diagnostics; no learning payloads."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class BetaParticipantNote(Base):
    __tablename__ = "beta_participant_notes"
    __table_args__ = (
        CheckConstraint("length(text) <= 2000", name="ck_beta_note_text"),
        CheckConstraint("version >= 1", name="ck_beta_note_version"),
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    text: Mapped[str] = mapped_column(Text, server_default="")
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[int] = mapped_column(BigInteger)


class BetaReportReview(Base):
    __tablename__ = "beta_report_reviews"
    __table_args__ = (
        CheckConstraint("status IN ('new', 'work', 'check', 'done')", name="ck_beta_review_status"),
        CheckConstraint("length(note) <= 2000", name="ck_beta_review_note"),
        CheckConstraint("version >= 1", name="ck_beta_review_version"),
    )
    report_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("learner_reports.id", ondelete="CASCADE"),
        primary_key=True,
    )
    status: Mapped[str] = mapped_column(Text, server_default="new")
    note: Mapped[str] = mapped_column(Text, server_default="")
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[int] = mapped_column(BigInteger)


class BetaIncident(Base):
    __tablename__ = "beta_incidents"
    __table_args__ = (
        CheckConstraint("length(category) BETWEEN 1 AND 32", name="ck_beta_incident_category"),
        CheckConstraint("length(code) BETWEEN 1 AND 64", name="ck_beta_incident_code"),
        CheckConstraint("severity IN ('warning', 'error')", name="ck_beta_incident_severity"),
        CheckConstraint(
            "outcome IN ('rejected', 'fallback_text', 'failed', 'unknown', 'accepted')",
            name="ck_beta_incident_outcome",
        ),
        CheckConstraint("length(event_key) BETWEEN 1 AND 160", name="ck_beta_incident_key"),
    )
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        Identity(),
        primary_key=True,
    )
    user_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="SET NULL"),
    )
    category: Mapped[str] = mapped_column(Text)
    code: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text, server_default="warning")
    outcome: Mapped[str] = mapped_column(Text, server_default="unknown")
    reply_id: Mapped[int | None] = mapped_column(BigInteger)
    job_id: Mapped[int | None] = mapped_column(BigInteger)
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger)
    event_key: Mapped[str] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )


class BetaAdminAction(Base):
    __tablename__ = "beta_admin_actions"
    __table_args__ = (
        CheckConstraint("action IN ('admit', 'revoke')", name="ck_beta_action_action"),
        CheckConstraint("state IN ('pending', 'completed')", name="ck_beta_action_state"),
    )
    request_id: Mapped[str] = mapped_column(Text, primary_key=True)
    owner_id: Mapped[int] = mapped_column(BigInteger)
    target_user_id: Mapped[int] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, server_default="pending")
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BetaTrackingState(Base):
    __tablename__ = "beta_tracking_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_beta_tracking_singleton"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

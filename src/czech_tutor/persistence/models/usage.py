"""Durable usage ledger and the shared admission lock."""

from datetime import date, datetime
from typing import Literal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class UsageAccount(Base):
    __tablename__ = "usage_accounts"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_user_id"), primary_key=True, autoincrement=False
    )
    trial_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UsageOperation(Base):
    __tablename__ = "usage_operations"
    __table_args__ = (
        CheckConstraint("resource IN ('asr', 'llm', 'tts')", name="ck_usage_resource"),
        CheckConstraint("purpose IN ('reply', 'compaction', 'recap')", name="ck_usage_purpose"),
        CheckConstraint("purpose NOT IN ('compaction', 'recap') OR resource = 'llm'",
                        name="ck_usage_compaction_resource"),
        CheckConstraint(
            "state IN ('reserved', 'submitted', 'settled', 'unknown', 'failed', 'cancelled')",
            name="ck_usage_state",
        ),
        CheckConstraint("units > 0 AND reserve_micro >= 0", name="ck_usage_positive"),
        CheckConstraint("actual_micro IS NULL OR actual_micro >= 0", name="ck_usage_actual"),
    )

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("usage_accounts.user_id"), index=True)
    resource: Mapped[str] = mapped_column(Text)
    purpose: Mapped[Literal["reply", "compaction", "recap"]] = mapped_column(
        Text, default="reply", server_default="reply"
    )
    units: Mapped[int] = mapped_column(Integer)
    quota_period: Mapped[str] = mapped_column(Text, index=True)
    budget_day: Mapped[date] = mapped_column(Date, index=True)
    budget_month: Mapped[str] = mapped_column(Text, index=True)
    state: Mapped[str] = mapped_column(Text)
    reserve_micro: Mapped[int] = mapped_column(BigInteger)
    actual_micro: Mapped[int | None] = mapped_column(BigInteger)
    external_id: Mapped[str | None] = mapped_column(Text)
    quota_refunded: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class UsageMutex(Base):
    __tablename__ = "usage_mutex"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    version: Mapped[int] = mapped_column(BigInteger, server_default="0")


class UsageSlot(Base):
    __tablename__ = "usage_slots"

    token: Mapped[str] = mapped_column(Text, primary_key=True)
    request_key: Mapped[str] = mapped_column(Text, unique=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class UsageWarning(Base):
    """Notification attempts claimed once per budget period and severity."""

    __tablename__ = "usage_warnings"
    __table_args__ = (CheckConstraint("threshold IN (70, 90)", name="ck_usage_warning_threshold"),)

    period_key: Mapped[str] = mapped_column(Text, primary_key=True)
    threshold: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)

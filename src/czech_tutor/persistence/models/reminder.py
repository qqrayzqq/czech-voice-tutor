"""Opt-in practice reminders and content-free delivery deduplication."""

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class ReminderPreference(Base):
    __tablename__ = "reminder_preferences"
    __table_args__ = (CheckConstraint("revision >= 0", name="ck_reminder_revision"),)

    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    days: Mapped[list[int]] = mapped_column(
        JSON,
        default=lambda: [0, 1, 2, 3, 4],
        server_default="[0,1,2,3,4]",
    )
    time: Mapped[str] = mapped_column(Text, default="19:00", server_default="19:00")
    timezone: Mapped[str] = mapped_column(
        Text, default="Europe/Prague", server_default="Europe/Prague"
    )
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class ReminderDelivery(Base):
    __tablename__ = "reminder_deliveries"
    __table_args__ = (
        CheckConstraint(
            "state IN ('claimed', 'sent', 'failed', 'skipped')", name="ck_reminder_delivery_state"
        ),
        CheckConstraint(
            "last_action IS NULL OR last_action IN ('start', 'later', 'off')",
            name="ck_reminder_delivery_action",
        ),
    )

    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.telegram_user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    local_date: Mapped[date] = mapped_column(Date, primary_key=True)
    token: Mapped[str] = mapped_column(Text, unique=True)
    state: Mapped[str] = mapped_column(Text, default="claimed", server_default="claimed")
    preference_revision: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_action: Mapped[str | None] = mapped_column(Text)

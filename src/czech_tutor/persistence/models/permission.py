"""Minimal platform permission state and content-free evidence, including before onboarding."""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, Integer, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class PermissionState(Base):
    __tablename__ = "permission_states"
    __table_args__ = (CheckConstraint("revision >= 0", name="ck_permission_revision"),)
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    purpose: Mapped[str] = mapped_column(Text, primary_key=True)
    granted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    version: Mapped[str] = mapped_column(Text, default="", server_default="")
    revision: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_action: Mapped[str | None] = mapped_column(Text)


class PermissionEvent(Base):
    __tablename__ = "permission_events"
    __table_args__ = (
        CheckConstraint(
            "action IN ('grant','withdraw','refuse','delivery_blocked')",
            name="ck_permission_action",
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    purpose: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    version: Mapped[str] = mapped_column(Text)
    notice_hash: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

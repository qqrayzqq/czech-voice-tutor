"""Manual pilot admission and short-lived owner-bound deletion confirmation."""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class AccessMutex(Base):
    __tablename__ = "access_mutex"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)


class AccessRequest(Base):
    __tablename__ = "access_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'revoked')", name="ck_access_requests_status"
        ),
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_user_id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    admitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeleteConfirmation(Base):
    __tablename__ = "delete_confirmations"
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.telegram_user_id", ondelete="CASCADE"), primary_key=True
    )
    token: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DeletedInput(Base):
    """Content-free deduplication identity retained after learning-history erasure."""

    __tablename__ = "deleted_inputs"

    telegram_chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    telegram_message_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=False
    )

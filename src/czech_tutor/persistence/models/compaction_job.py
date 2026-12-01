"""Durable compaction boundaries without copies of conversation content."""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from czech_tutor.persistence.models.base import Base


class CompactionJob(Base):
    __tablename__ = "compaction_jobs"
    __table_args__ = (
        UniqueConstraint(
            "conversation_id", "reset_after_id", "through_id", name="uq_compaction_boundary"
        ),
        CheckConstraint(
            "state IN ('claimed', 'submitted', 'completed', 'failed', 'stale')",
            name="ck_compaction_state",
        ),
        CheckConstraint(
            "reset_after_id >= 0 AND base_version >= 0 AND through_id > 0",
            name="ck_compaction_boundary",
        ),
    )

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(BigInteger)
    reset_after_id: Mapped[int] = mapped_column(BigInteger)
    base_version: Mapped[int] = mapped_column(BigInteger)
    through_id: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(Text)
    lease_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

"""Submit optional, bounded feedback about a saved answer without spending a lesson."""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.models.engagement import LearnerReport
from czech_tutor.persistence.users import get_user
from czech_tutor.tutor.product_events import owned_delivered_reply, record_product_event


class ReportCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: UUID
    kind: Literal["correction", "hint", "translation", "voice", "interface", "answer"]
    origin_view: Literal["corrections", "reply"] | None = None
    comment: str = Field(default="", max_length=1000)

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, value: str) -> str:
        return value.strip()


class ReportNotFound(Exception):
    pass


class ReportConflict(Exception):
    pass


class ReportLimit(Exception):
    pass


@dataclass(frozen=True)
class ReportResult:
    report_id: int
    created: bool


@dataclass(frozen=True)
class ReportReview:
    report_id: int
    user_id: int
    reply_id: int
    kind: str
    comment: str
    created_at: datetime
    origin_view: str | None = None


async def reports_for_review(session: AsyncSession, *, limit: int = 10) -> list[ReportReview]:
    """Private reviewer query: explicitly submitted comments, never lesson text."""
    rows = (await session.execute(
        select(LearnerReport).order_by(LearnerReport.id.desc()).limit(max(1, min(limit, 20)))
    )).scalars().all()
    return [ReportReview(row.id, row.user_id, row.reply_id, row.kind, row.comment, row.created_at,
                         getattr(row, "origin_view", None)) for row in rows]


async def submit_report(
    session: AsyncSession, user_id: int, reply_id: int, command: ReportCommand,
    *, now: datetime | None = None,
) -> ReportResult:
    """Serialize submissions per learner; caller owns commit and error handling."""
    if await get_user(session, user_id, lock=True) is None:
        raise ReportNotFound("Profile not found.")
    if not await owned_delivered_reply(session, user_id, reply_id):
        raise ReportNotFound("Reply not found.")
    previous = (await session.execute(
        select(LearnerReport).where(LearnerReport.user_id == user_id,
                                    LearnerReport.request_id == str(command.request_id))
    )).scalar_one_or_none()
    if previous is not None:
        if (previous.reply_id, previous.kind, previous.comment,
            getattr(previous, "origin_view", None)) != (
            reply_id, command.kind, command.comment, command.origin_view,
        ):
            raise ReportConflict("Report request identity is already in use.")
        return ReportResult(previous.id, False)
    now = (now or datetime.now(UTC)).astimezone(UTC)
    start = datetime.combine(now.date(), time.min, UTC)
    count = (await session.execute(
        select(func.count()).select_from(LearnerReport).where(
            LearnerReport.user_id == user_id, LearnerReport.created_at >= start,
            LearnerReport.created_at < start + timedelta(days=1),
        )
    )).scalar_one()
    if count >= 5:
        raise ReportLimit("Daily report limit reached.")
    report = LearnerReport(user_id=user_id, reply_id=reply_id,
                           request_id=str(command.request_id), kind=command.kind,
                           origin_view=command.origin_view, comment=command.comment, created_at=now)
    session.add(report)
    await session.flush()
    await record_product_event(session, user_id, "report_submitted", f"report:{report.id}",
                               reply_id=reply_id, now=now)
    return ReportResult(report.id, True)

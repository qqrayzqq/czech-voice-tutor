"""Optional product feedback, bounded submissions and shared persistent invitation claims."""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from czech_tutor.persistence.models import Conversation, Message
from czech_tutor.persistence.models.general_feedback import GeneralFeedback, GeneralFeedbackPrompt
from czech_tutor.persistence.users import get_user


class FeedbackCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: UUID
    value: Literal["1", "2", "3", "4", "5", "yes", "partly", "no"]
    comment: str = Field(default="", max_length=1000)

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, value: str) -> str:
        return value.strip()


class FeedbackNotFound(Exception):
    pass


class FeedbackConflict(Exception):
    pass


class FeedbackLimit(Exception):
    pass


@dataclass(frozen=True)
class FeedbackResult:
    feedback_id: int
    created: bool


@dataclass(frozen=True)
class FeedbackReview:
    feedback_id: int
    user_id: int
    value: str
    comment: str
    created_at: datetime


def _review(row: GeneralFeedback) -> FeedbackReview:
    return FeedbackReview(row.id, row.user_id, row.value, row.comment, row.created_at)


async def submit_feedback(
    session: AsyncSession,
    user_id: int,
    command: FeedbackCommand,
    *,
    now: datetime | None = None,
) -> FeedbackResult:
    """The caller commits; the shared user lock serializes cap, replay and prompt claims."""
    if user_id <= 0 or await get_user(session, user_id, lock=True) is None:
        raise FeedbackNotFound("Profile not found.")
    previous = (
        await session.execute(
            select(GeneralFeedback).where(
                GeneralFeedback.user_id == user_id,
                GeneralFeedback.request_id == str(command.request_id),
            )
        )
    ).scalar_one_or_none()
    if previous is not None:
        if (previous.value, previous.comment) != (command.value, command.comment):
            raise FeedbackConflict("Feedback request identity is already in use.")
        return FeedbackResult(previous.id, False)
    now = (now or datetime.now(UTC)).astimezone(UTC)
    start = datetime.combine(now.date(), time.min, UTC)
    count = (
        await session.execute(
            select(func.count())
            .select_from(GeneralFeedback)
            .where(
                GeneralFeedback.user_id == user_id,
                GeneralFeedback.created_at >= start,
                GeneralFeedback.created_at < start + timedelta(days=1),
            )
        )
    ).scalar_one()
    if count >= 3:
        raise FeedbackLimit("Daily feedback limit reached.")
    row = GeneralFeedback(
        user_id=user_id,
        request_id=str(command.request_id),
        value=command.value,
        comment=command.comment,
        created_at=now,
    )
    session.add(row)
    await session.flush()
    return FeedbackResult(row.id, True)


async def claim_general_feedback_prompt(
    session: AsyncSession,
    user_id: int,
    *,
    now: datetime | None = None,
) -> bool:
    """Claim at most one invitation across finish/quota channels, including after resets."""
    if user_id <= 0 or await get_user(session, user_id, lock=True) is None:
        return False
    if (
        await session.execute(
            select(GeneralFeedbackPrompt.user_id).where(
                GeneralFeedbackPrompt.user_id == user_id,
            )
        )
    ).scalar_one_or_none() is not None:
        return False
    if (
        await session.execute(
            select(GeneralFeedback.id)
            .where(
                GeneralFeedback.user_id == user_id,
            )
            .limit(1)
        )
    ).scalar_one_or_none() is not None:
        return False
    source, reply = aliased(Message), aliased(Message)
    count = (
        await session.execute(
            select(func.count())
            .select_from(source)
            .join(Conversation, Conversation.id == source.conversation_id)
            .join(
                reply,
                and_(
                    reply.reply_to_message_id == source.id,
                    reply.conversation_id == source.conversation_id,
                ),
            )
            .where(
                Conversation.telegram_user_id == user_id,
                source.role == "user",
                source.telegram_chat_id == user_id,
                source.telegram_message_id > 0,
                source.generation_status == "completed",
                source.feedback_status != "superseded",
                ~func.ltrim(source.text).like("/%"),
                reply.role == "assistant",
                reply.telegram_chat_id == user_id,
                reply.telegram_message_id > 0,
                reply.feedback_status != "superseded",
            )
        )
    ).scalar_one()
    if count < 5:
        return False
    session.add(GeneralFeedbackPrompt(user_id=user_id, claimed_at=now or datetime.now(UTC)))
    await session.flush()
    return True


async def claim_feedback_notification(
    session: AsyncSession,
    feedback_id: int,
) -> FeedbackReview | None:
    """Commit this single attempt before any network call; failed sends remain reviewable."""
    row = (
        await session.execute(
            update(GeneralFeedback)
            .where(
                GeneralFeedback.id == feedback_id,
                GeneralFeedback.notification_attempted_at.is_(None),
            )
            .values(notification_attempted_at=datetime.now(UTC))
            .returning(GeneralFeedback)
        )
    ).scalar_one_or_none()
    return _review(row) if row is not None else None


async def feedback_for_review(session: AsyncSession, *, limit: int = 10) -> list[FeedbackReview]:
    rows = (
        (
            await session.execute(
                select(GeneralFeedback)
                .order_by(GeneralFeedback.id.desc())
                .limit(max(1, min(limit, 20)))
            )
        )
        .scalars()
        .all()
    )
    return [_review(row) for row in rows]

"""Small, deduplicated pilot counters; never store conversation text here."""

import re
from datetime import UTC, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from czech_tutor.persistence.beta import feedback_error_reply_exists
from czech_tutor.persistence.models import Conversation, Message, User
from czech_tutor.persistence.models.engagement import ProductEvent

EventName = Literal[
    "reply_delivered",
    "practice_started",
    "practice_finished",
    "feedback_opened",
    "translation_requested",
    "quota_reached",
    "report_submitted",
    "reminder_sent",
    "reminder_opened",
    "text_received",
    "voice_received",
    "feedback_tab_opened",
    "answer_tab_opened",
    "hint_opened",
    "summary_opened",
    "summary_details_opened",
]
EVENT_NAMES = frozenset(EventName.__args__)
_PRAGUE = ZoneInfo("Europe/Prague")
_KEY = re.compile(r"[a-zA-Z0-9:_.-]{1,128}\Z")


class ClientEventCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: Literal[
        "feedback_opened", "translation_requested", "reminder_opened",
        "feedback_tab_opened", "answer_tab_opened", "hint_opened",
        "summary_opened", "summary_details_opened",
    ]
    reply_id: int | None = Field(default=None, gt=0, le=2**63 - 1)
    session_id: int | None = Field(default=None, gt=0, le=2**63 - 1)
    source: str = Field(
        default="reply",
        max_length=80,
        pattern=r"^(reply|note|correction\.\d+\.(original|corrected|explanation))$",
    )
    reminder_token: str | None = Field(default=None, pattern=r"^[0-9a-f]{24}$")

    @model_validator(mode="after")
    def validate_context(self):
        if self.name in {"summary_opened", "summary_details_opened"}:
            if (self.session_id is None or self.reply_id is not None
                    or self.reminder_token is not None or self.source != "reply"):
                raise ValueError("Summary events require only a session identifier.")
        elif self.session_id is not None:
            raise ValueError("Only summary events accept a session identifier.")
        elif self.name == "reminder_opened":
            if self.reminder_token is None or self.reply_id is not None or self.source != "reply":
                raise ValueError("Reminder events require only a delivery token.")
        elif self.reply_id is None or self.reminder_token is not None:
            raise ValueError("Reply events require a reply identifier.")
        if self.name in {"feedback_opened", "feedback_tab_opened", "answer_tab_opened"}:
            if self.source != "reply":
                raise ValueError("Tab events do not accept a translation source.")
        if self.name == "hint_opened" and not (
            self.source == "note" or re.fullmatch(r"correction\.\d+\.explanation", self.source)
        ):
            raise ValueError("Hint events require an explanation source.")
        return self


async def owned_delivered_reply(session: AsyncSession, user_id: int, reply_id: int) -> bool:
    statement = (
        select(Message.id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.telegram_user_id == user_id,
            Message.id == reply_id,
            Message.role == "assistant",
            Message.telegram_chat_id == user_id,
            Message.telegram_message_id.is_not(None),
        )
    )
    return (await session.execute(statement)).scalar_one_or_none() is not None


async def record_product_event(
    session: AsyncSession,
    user_id: int,
    name: EventName,
    key: str,
    *,
    reply_id: int | None = None,
    now: datetime | None = None,
) -> bool:
    """Record one fact in the caller's short transaction; safe to replay."""
    if name not in EVENT_NAMES or not _KEY.fullmatch(key):
        raise ValueError("Invalid product event identity.")
    # Acquire the FK parent before a deduplication index row. Native controls may
    # already hold this learner FOR UPDATE; inserting first would invert that order.
    owner = (
        await session.execute(
            select(User.telegram_user_id)
            .where(User.telegram_user_id == user_id)
            .with_for_update(read=True, key_share=True)
        )
    ).scalar_one_or_none()
    if owner is None:
        return False
    if name == "feedback_tab_opened":
        if reply_id is None:
            return False
        eligible = (await session.execute(
            select(feedback_error_reply_exists(user_id, reply_id))
        )).scalar_one()
        if not eligible:
            return False
    elif reply_id is not None and not await owned_delivered_reply(session, user_id, reply_id):
        return False
    result = await session.execute(
        insert(ProductEvent)
        .values(
            user_id=user_id,
            name=name,
            key=key,
            reply_id=reply_id,
            created_at=now or datetime.now(UTC),
        )
        .on_conflict_do_nothing(index_elements=["user_id", "name", "key"])
        .returning(ProductEvent.id)
    )
    return result.scalar_one_or_none() is not None


async def _record_daily_client_event(
    session: AsyncSession,
    user_id: int,
    name: EventName,
    prefix: str,
    now: datetime,
    *,
    reply_id: int | None = None,
) -> bool:
    """Use a Prague day identity and recognize immutable legacy UTC identities."""
    day = now.astimezone(_PRAGUE).date()
    start = datetime.combine(day, time.min, tzinfo=_PRAGUE).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=_PRAGUE).astimezone(UTC)
    key = f"{prefix}:prague:{day.isoformat()}"
    # A Prague day crosses at most two UTC dates, including on 23/25-hour DST days.
    # Exact keys preserve source/session boundaries; timestamps decide legacy day membership.
    compatible_keys = {
        key,
        f"{prefix}:{start.date().isoformat()}",
        f"{prefix}:{(end - timedelta(microseconds=1)).date().isoformat()}",
    }
    recorded = (
        await session.execute(
            select(ProductEvent.id)
            .where(
                ProductEvent.user_id == user_id,
                ProductEvent.name == name,
                ProductEvent.reply_id == reply_id
                if reply_id is not None
                else ProductEvent.reply_id.is_(None),
                ProductEvent.key.in_(compatible_keys),
                ProductEvent.created_at >= start,
                ProductEvent.created_at < end,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if recorded is not None:
        return False
    # Concurrent current writers converge on this canonical unique identity.
    return await record_product_event(session, user_id, name, key, reply_id=reply_id, now=now)


async def record_client_event(
    session: AsyncSession,
    user_id: int,
    command: ClientEventCommand,
    *,
    now: datetime | None = None,
) -> bool:
    """Resolve client references and derive bounded identities on the server."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    if command.session_id is not None:
        from czech_tutor.persistence.models.practice import PracticeSession
        from czech_tutor.persistence.models.practice_recap import PracticeRecap

        saved = (await session.execute(select(PracticeSession).where(
            PracticeSession.id == command.session_id,
            PracticeSession.telegram_user_id == user_id,
        ))).scalar_one_or_none()
        if saved is None:
            return False
        content = saved.summary or {}
        has_content = any(content.get(key) for key in (
            "practice_points", "review_focus", "progress_observations", "recap_next_step",
        ))
        if not has_content:
            has_content = (await session.execute(select(PracticeRecap.session_id).where(
                PracticeRecap.session_id == saved.id,
                PracticeRecap.telegram_user_id == user_id,
                PracticeRecap.state == "ready", PracticeRecap.result.is_not(None),
            ))).scalar_one_or_none() is not None
        if not has_content:
            return False
        return await _record_daily_client_event(
            session,
            user_id,
            command.name,
            f"session:{saved.id}",
            now,
        )
    if command.name == "reminder_opened":
        from czech_tutor.persistence.models.reminder import ReminderDelivery

        delivery = (
            await session.execute(
                select(ReminderDelivery).where(
                    ReminderDelivery.user_id == user_id,
                    ReminderDelivery.token == command.reminder_token,
                    ReminderDelivery.state == "sent",
                )
            )
        ).scalar_one_or_none()
        if delivery is None:
            return False
        return await record_product_event(
            session, user_id, command.name, command.reminder_token, now=now
        )
    if not await owned_delivered_reply(session, user_id, command.reply_id):
        return False
    if command.name in {"translation_requested", "hint_opened"}:
        from czech_tutor.tutor.feedback_service import load_reply_feedback, translation_texts

        feedback = await load_reply_feedback(session, command.reply_id, user_id)
        if feedback is None or not translation_texts(feedback).get(command.source, "").strip():
            return False
    return await _record_daily_client_event(
        session,
        user_id,
        command.name,
        f"reply:{command.reply_id}:{command.source}",
        now,
        reply_id=command.reply_id,
    )


async def event_totals(
    session: AsyncSession,
    start: datetime,
    end: datetime,
    *,
    excluded_user_ids: frozenset[int] = frozenset(),
) -> dict[str, dict[str, int]]:
    """Private admin helper: counts only, without identities or lesson content."""
    statement = (
        select(ProductEvent.name, func.count(), func.count(func.distinct(ProductEvent.user_id)))
        .where(
            ProductEvent.created_at >= start,
            ProductEvent.created_at < end,
            ProductEvent.user_id.not_in(excluded_user_ids),
        )
        .group_by(ProductEvent.name)
    )
    return {
        name: {"events": events, "users": users}
        for name, events, users in (await session.execute(statement)).all()
    }

"""Bounded, content-free beta diagnostics that never interrupt learner requests."""

import asyncio
import hashlib
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence.models import User
from czech_tutor.persistence.models.beta import BetaIncident
from czech_tutor.tutor.product_events import record_product_event

logger = logging.getLogger(__name__)
SessionFactory = async_sessionmaker[AsyncSession]
RECORD_TIMEOUT_SECONDS = 0.25
_CODES = {
    "request": frozenset({"busy", "storage_failed", "timed_out"}),
    "voice": frozenset({"duration_limit", "size_limit", "download_failed", "empty_audio",
                        "no_speech", "asr_rejected", "context_limit",
                        "asr_failed", "active_job", "processing_failed",
                        "input_limit", "storage_failed", "llm_failed", "not_connected"}),
    "text": frozenset({"input_limit", "empty_input", "llm_failed", "storage_failed"}),
    "speech": frozenset({"synthesis_failed", "quota_fallback", "storage_failed"}),
    "delivery": frozenset({"send_unknown", "receipt_unknown", "notice_unknown",
                           "speech_receipt_unknown"}),
}
_KEY = re.compile(r"[a-zA-Z0-9:_.-]{1,160}\Z")


async def record_incident(
    session_factory: SessionFactory | None,
    user_id: int | None,
    category: str,
    code: str,
    *,
    severity: str = "warning",
    outcome: str = "unknown",
    reply_id: int | None = None,
    job_id: int | None = None,
    telegram_message_id: int | None = None,
    event_key: str | None = None,
) -> bool:
    """Store allowlisted facts only; cancellation always belongs to the caller."""
    if session_factory is None:
        return False
    if (code not in _CODES.get(category, ()) or severity not in {"warning", "error"}
            or outcome not in {"rejected", "fallback_text", "failed", "unknown", "accepted"}):
        return False
    if any(value is not None and (type(value) is not int or not 0 < value <= 2**63 - 1)
           for value in (user_id, reply_id, job_id, telegram_message_id)):
        return False
    identity = f"{user_id}:{reply_id}:{job_id}:{telegram_message_id}"
    if all(value is None for value in (reply_id, job_id, telegram_message_id)):
        identity = uuid4().hex
    if event_key is not None:
        if not isinstance(event_key, str) or not _KEY.fullmatch(event_key):
            return False
        identity = hashlib.sha256(event_key.encode("ascii")).hexdigest()
    key = f"incident:{category}:{code}:{identity}"
    if not _KEY.fullmatch(key):
        return False
    try:
        async with asyncio.timeout(RECORD_TIMEOUT_SECONDS):
            async with session_factory.begin() as session:
                owner = user_id
                if owner is not None:
                    owner = (await session.execute(select(User.telegram_user_id).where(
                        User.telegram_user_id == owner,
                    ).with_for_update(read=True, key_share=True))).scalar_one_or_none()
                result = await session.execute(insert(BetaIncident).values(
                    user_id=owner, category=category, code=code, severity=severity, outcome=outcome,
                    reply_id=reply_id, job_id=job_id, telegram_message_id=telegram_message_id,
                    event_key=key, created_at=datetime.now(UTC),
                ).on_conflict_do_nothing(index_elements=["event_key"]).returning(BetaIncident.id))
                return result.scalar_one_or_none() is not None
    except Exception:
        logger.warning("Beta incident recording unavailable")
        return False


class IncomingEventMiddleware(BaseMiddleware):
    """Register after authorization filters, before request/quota preflight middleware."""

    def __init__(
        self, session_factory: SessionFactory,
        *, excluded_user_ids: frozenset[int] = frozenset(),
        excluded_texts: frozenset[str] = frozenset(),
    ) -> None:
        self.sessions = session_factory
        self.excluded_users = excluded_user_ids
        self.excluded_texts = excluded_texts

    async def __call__(
        self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject, data: dict[str, Any],
    ) -> Any:
        if (isinstance(event, Message) and event.from_user is not None
                and event.chat.type == "private" and event.message_id > 0
                and event.from_user.id == event.chat.id
                and event.from_user.id not in self.excluded_users):
            name = "voice_received" if event.voice is not None else (
                "text_received" if event.text and not event.text.lstrip().startswith("/")
                and event.text not in self.excluded_texts else None
            )
            if name is not None:
                try:
                    async with asyncio.timeout(RECORD_TIMEOUT_SECONDS):
                        async with self.sessions.begin() as session:
                            await record_product_event(
                                session, event.from_user.id, name,
                                f"tg:{event.chat.id}:{event.message_id}",
                            )
                except Exception:
                    logger.warning("Beta incoming event recording unavailable")
        return await handler(event, data)

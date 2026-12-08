"""Explicit owner inspection of one reported, owned and delivered saved lesson."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from czech_tutor.persistence.models.engagement import LearnerReport
from czech_tutor.tutor.beta_admin import BetaNotFound
from czech_tutor.tutor.feedback_service import load_reply_feedback
from czech_tutor.tutor.product_events import owned_delivered_reply


async def load_report_context(
    sessions: async_sessionmaker[AsyncSession],
    report_id: int,
) -> dict:
    """Resolve only an existing report; never accept an arbitrary learner/reply identifier."""
    async with sessions.begin() as session:
        report = (
            await session.execute(
                select(
                    LearnerReport.id,
                    LearnerReport.user_id,
                    LearnerReport.reply_id,
                    LearnerReport.origin_view,
                    LearnerReport.kind,
                ).where(LearnerReport.id == report_id)
            )
        ).one_or_none()
        if report is None:
            raise BetaNotFound
        if not await owned_delivered_reply(session, report.user_id, report.reply_id):
            raise BetaNotFound
        feedback = await load_reply_feedback(session, report.reply_id, report.user_id)
        if feedback is None:
            raise BetaNotFound

        truncated = len(feedback.corrections) > 20

        def clip(value: str, limit: int) -> str:
            nonlocal truncated
            if len(value) > limit:
                truncated = True
            return value[:limit]

        # Preserve the canonical feedback service's synthetic-source/status withholding.
        # Do not expose audio handles, ASR metadata, preferences or neighbouring messages.
        result = {
            "report_id": report.id,
            "user_id": report.user_id,
            "reply_id": report.reply_id,
            "origin_view": report.origin_view,
            "kind": report.kind,
            "available": True,
            "feedback_status": feedback.feedback_status,
            "source_type": feedback.source_type,
            "source_text": clip(feedback.source_text, 4000),
            "reply_cs": clip(feedback.reply_cs, 8000),
            "note_ru": clip(feedback.note_ru, 4000),
            "feedback_language": feedback.feedback_language,
            "corrections": [
                {
                    field: clip(getattr(correction, field), 2000)
                    for field in ("original", "corrected", "explanation_ru", "kind")
                }
                for correction in feedback.corrections[:20]
            ],
        }
        result["truncated"] = truncated
        return result
